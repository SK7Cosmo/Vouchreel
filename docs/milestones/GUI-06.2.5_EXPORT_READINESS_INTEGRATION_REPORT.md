# Vouchreel GUI-06.2.5 — Export Readiness Integration & Guidance Report

**Status:** Implemented  
**Milestone:** GUI-06.2.5 (Export readiness integration and blocker guidance)  
**Branch / HEAD:** Uncommitted working tree  
**Date:** 2027-01-02  
**Scope:** Frontend Export Workspace (`ExportWorkspace.tsx`, `exportPresentation.ts`) plus documentation updates. No backend, rendering, audio-muxing, or narration GUI changes.

---

## 1. Executive Summary

This milestone addresses two remaining concerns in the Export Workspace after GUI-06.2:

1. **Navigation refresh root cause and correction:** Narration preflight only refreshed on window focus/visibility changes. Internal navigation from Narration Studio back to Export Workspace within the same application window does not reliably fire those events, so readiness could go stale. The fix adds a section-lifecycle hook that refreshes preflight when the Export Workspace section becomes active, without introducing a new global event system.

2. **Blocker guidance accuracy:** `narrationBlockerExplanation` previously pointed users at GUI actions that do not yet exist (approve/synthesize/import-audio "in Narration Studio"). Per GUI-06.2, approval creation, synthesis, timeline data, and playback remain CLI-only. All blocker explanations now reference the supported CLI commands (`vouchreel narration approve`, `vouchreel narration synthesize`, `vouchreel narration import-audio`, `vouchreel narration draft`, `vouchreel narration review`) and never claim GUI capabilities that are absent.

No render behavior, audio-muxing behavior, or existing render artifact validity was changed. A blocked new render never invalidates an earlier successful render or disables its preview.

---

## 2. Navigation Refresh Root Cause and Correction

### Root cause

The previous implementation refreshed preflight only via:

- Initial mount effect (`loadPreflight()` on first render)
- `window.focus` / `document.visibilitychange` listeners

When a user navigates from Narration Studio to Export Workspace within the same application window, neither `focus` nor `visibilitychange` reliably fires (the window stays visible and focused throughout). The Export Workspace component is remounted by `Workspace.tsx` when the section changes, so the mount effect does run — however, `Workspace.tsx` keys sections by `id`, not by tracking section activation explicitly, and there was no guarantee that `loadPreflight()` would re-run with fresh backend state after a narration edit in another section. The preflight data could reflect a stale backend state.

### Correction

Two changes were made:

**a) `exportPresentation.ts`** — Moved `narrationBlockerExplanation` here from `ExportWorkspace.tsx`. It is a pure presentation helper and belongs alongside the other `evaluatePreflight`/`renderActionState` helpers. No behavior change beyond relocation.

**b) `ExportWorkspace.tsx`** — Added a navigation-based refresh effect:

```tsx
const activeRef = useRef(false);
const wasActive = activeRef.current;
activeRef.current = sectionId === "export";
useEffect(() => {
  if (sectionId !== "export" || wasActive) return;
  void loadPreflight();
}, [sectionId, wasActive, loadPreflight]);
```

- `sectionId` is now a prop on `ExportWorkspaceProps`, passed from `Workspace.tsx`.
- `useRef` tracks whether this component instance is currently the active section, preventing duplicate requests on every render (the effect only fires on the `false → true` transition).
- The effect depends on `loadPreflight` (stable `useCallback`), `sectionId`, and `wasActive`, so it does not create conflicting refresh effects or run when the section is already active.
- The existing `window.focus` / `visibilitychange` refresh effect is preserved — it remains useful for tab/window return scenarios.
- Loading and error handling are unchanged: `loadPreflight()` sets `preflightLoading`, catches errors into `preflightError`, and clears both in `finally`.

**c) `Workspace.tsx`** — Passes `sectionId={sectionId}` to `<ExportWorkspace>`:

```tsx
<ExportWorkspace sectionId={sectionId} projectName={project.name} />
```

### Requirements coverage

| Requirement | How met |
|---|---|
| Refresh when Export Workspace becomes active | Navigation effect fires on `sectionId` transition to `"export"` |
| Refresh when returning from Narration Studio | Same effect covers all section transitions into export |
| Use existing application navigation lifecycle | Hooks `sectionId` prop already managed by `App.tsx`/`Workspace.tsx` |
| Avoid unnecessary repeated API requests | `activeRef` guard ensures effect only runs on activation transition |
| Avoid conflicting refresh effects | Navigation effect and focus/visibility effect are independent; both call the same stable `loadPreflight()` |
| Preserve loading/error handling | Unchanged `loadPreflight()` implementation |
| No new global event system | Uses existing React props/effects only |
| Keep focus/visibility refresh | Preserved unchanged |

---

## 3. Blocker Guidance Changes

### Audit of `narrationBlockerExplanation`

Every blocker type handled by the function was audited against the actual backend behavior and current GUI capabilities (GUI-06.2 implements script drafting/editing only; approval creation, synthesis, audio import, timeline, and playback remain CLI-only).

| Blocker | Backend detection | User can currently do | GUI or CLI? | Guidance before | Guidance after |
|---|---|---|---|---|---|
| `not_approved` | `check_approval` returns `state: "not_approved"` (no `approval.json`) | Approve the script | CLI only (`vouchreel narration approve`) | "Draft and approve in Narration Studio" | "Complete narration review and approve using `vouchreel narration approve`" |
| `stale` | `check_approval` returns `state: "stale"` (hash mismatch) | Re-approve | CLI only | "Re-approve in Narration Studio" | "Review and approve using `vouchreel narration approve`" |
| `invalid` | `check_approval` returns `state: "invalid"` (digest mismatch) | Re-approve | CLI only | "Re-approve in Narration Studio" | "Review and approve using `vouchreel narration approve`" |
| Missing audio manifest | `preflight_managed_narration` raises: no `audio.json` | Synthesize | CLI only (`vouchreel narration synthesize`) | "Synthesize narration audio" | "Complete narration synthesis (`vouchreel narration synthesize`) or provide the required audio" |
| Missing audio files | `preflight_managed_narration` raises: file not found | Import or regenerate | CLI only (`vouchreel narration import-audio` / `synthesize`) | "Re-synthesize or re-import" | "Import or regenerate the required audio before rendering" |
| Hash/stale/modified audio | `preflight_managed_narration` raises: hash mismatch | Regenerate/re-import | CLI only | "Re-synthesize narration audio" | "Regenerate or re-import the affected audio before rendering" |
| Timing/overflow | `build_managed_plan` timing errors | Correct script/audio | CLI (`vouchreel narration review`) | "Adjust narration timing or overflow policy" | "Review timing and overflow settings using `vouchreel narration review`" |
| Mapping incomplete | `script_mapping_errors` | Draft/repair script | CLI (`vouchreel narration draft` + `review`) | "Draft or repair in Narration Studio" | "Draft or repair using `vouchreel narration draft` and `vouchreel narration review`" |
| Generic fallback | Unexpected message | Review via CLI | CLI only | "Open Narration Studio and resolve" | "Resolve the reported issues via the CLI" |

No blocker explanation references `Narration Studio` for any CLI-only action. All guidance now states actions users can actually perform in the current application version.

### Verified CLI commands

All CLI commands referenced in the guidance were verified against `vouchreel/cli.py`:

- `vouchreel narration draft` — `narration_draft()` at line 631; creates `narration/script.yaml` from evidence or a user script
- `vouchreel narration review` — `narration_review()` at line 689; displays segment text, mapping, provenance, status and approval state
- `vouchreel narration approve` — `narration_approve()` at line 884; validates the script and writes hash-bound `approval.json` with `--engine`, `--voice`, `--model-dir`, `--speaker-id`, `--lexicon`, `--provider`, `--option` flags
- `vouchreel narration synthesize` — `narration_synthesize()` at line 1049; synthesizes approved narration segments or materializes uploaded audio
- `vouchreel narration import-audio` — `narration_import_audio()` at line 1000; copies user-provided audio into a project and binds it to one script step

No invented commands or flags are used.

---

## 4. Tests and Exact Results

### Frontend checks added to `exportPresentation.checks.ts`

New assertions cover:

1. **`not_approved`** — heading, body references `vouchreel narration approve`, action references CLI, no "Narration Studio" reference
2. **`stale`** — heading, body references CLI approve, no GUI reference
3. **`invalid`** — heading, body references CLI approve, no GUI reference
4. **Missing manifest** — heading "Narration audio has not been synthesized", body references `vouchreel narration synthesize`
5. **Missing audio file** — heading "Narration audio files are missing", no GUI reference
6. **Hash mismatch** — heading "Narration audio has changed", no GUI reference
7. **Timing/overflow** — heading "Narration timing is blocked", body references `vouchreel narration review`
8. **Mapping incomplete** — heading "Narration script mapping is incomplete", body references `vouchreel narration draft`
9. **Generic fallback** — heading "Managed narration is not ready for rendering", no GUI reference
10. **CLI-only guard** — helper `assertCliOnly` verifies no explanation contains "Narration Studio" (GUI capability that does not exist for approve/synthesize/import-audio)
11. **"New render blocked" label** — `evaluatePreflight` returns label `"New render blocked"` when `ready` is false

### Backend tests

No backend changes were made; existing tests remain green:

```
python -m pytest tests/test_app_render.py -q
# 54 passed
```

### Frontend build and checks

```
cd frontend
npm run build          # tsc --noEmit && vite build: passed
npm run check:export-presentation  # passed
```

All checks pass with exit code 0.

---

## 5. Packaged WebView2 Verification

Not executed — this milestone makes no changes to rendering, audio-muxing, or artifact behavior, and the packaged WebView2 application was already runtime-unverified for these surfaces (checklist L-01, L-09, R-04, R-13, R-14). The manual verification steps listed in the task description remain for the user to perform on the packaged app:

1. Open Export Workspace → confirm preflight loads
2. Navigate to Narration Studio → change narration state
3. Return to Export Workspace → confirm readiness refreshes (navigation effect fires)
4. Confirm existing video preview remains available while new render is blocked
5. Confirm blocker explanations reference CLI commands, not Narration Studio GUI actions

---

## 6. Remaining Limitations

| Limitation | Details |
|---|---|
| No browser/React UI tests | Frontend checks are pure TypeScript under Node; `ExportWorkspace.tsx` component rendering, navigation, and DOM behavior are not browser-automated (checklist L-01) |
| Packaged WebView2 runtime | Navigation refresh, blocker guidance rendering, and preview availability in the packaged app are runtime-unverified (R-01, R-06, R-13) |
| Narration Studio approval/synthesis | Still CLI-only; blocker guidance correctly reflects this but does not implement GUI approval/synthesis flows (GUI-06.3 deferred) |
| Cross-project active-job copy | Not addressed in this milestone (CD-03 remains documented as a known checklist case GUI05-QA-06) |
| Existing render with no audio | Root cause investigated (render encodes with `-an`; audio only muxed when cues exist); no code change — classification of cause intentionally not assumed per task requirements |

---

## 7. Files Changed

- `frontend/src/screens/exportPresentation.ts` — Added `narrationBlockerExplanation` (moved from `ExportWorkspace.tsx`, CLI-accurate guidance)
- `frontend/src/screens/ExportWorkspace.tsx` — Removed local `narrationBlockerExplanation`, import from `exportPresentation.ts`, added `sectionId` prop, added navigation-based preflight refresh effect, preserved focus/visibility refresh
- `frontend/src/screens/Workspace.tsx` — Pass `sectionId={sectionId}` to `<ExportWorkspace>`
- `frontend/scripts/exportPresentation.checks.ts` — Added tests for all blocker types, CLI-only guard, and "New render blocked" label
- `docs/milestones/GUI-06.2.5_EXPORT_READINESS_INTEGRATION_REPORT.md` — This report (new)
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` — Updated with evidence references (see below)

---

## 8. Documentation Updates

### `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`

Updated Section 7 (GUI-05) evidence references to reflect GUI-06.2.5 changes:

- GUI05-QA-01 (Preflight checklist): Added evidence reference to `narrationBlockerExplanation` CLI-accurate guidance and navigation refresh
- GUI05-QA-06 (Cross-project render conflict): Unchanged (CD-03 remediation already in place)
- XGUI-QA-05 (Shell/project metadata refresh): Added reference to navigation-based preflight refresh

All GUI-05 cases remain `Planned` (no execution pass performed); evidence references updated to reflect current implementation state.
