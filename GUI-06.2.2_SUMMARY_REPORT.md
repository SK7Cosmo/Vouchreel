# GUI-06.2.2 — Simplified Narration Save & Acceptance Lifecycle: Summary Report

## Root Causes Addressed

1. **Redundant review action:** The `Mark ready` button required users to perform a separate review step after authoring and saving narration text. This contradicted the product principle that saving valid narration is explicit acceptance.
2. **Backend rejected disposition changes:** `vouchreel/app/narration.py::_merge_with_current()` rejected `disposition`/`omission_reason` changes, making the frontend's Omit/Restore actions non-functional at save time.
3. **Frontend trusted stored status without backend validation:** The UI presented `Ready` based on stored `status` rather than validating content validity on save, allowing empty required narration to potentially appear as Ready.

## New Save/Review Semantics

Saving valid narration is the user's explicit acceptance. There is no separate `Mark ready` action.

| User Action | Draft State (unsaved) | After Successful Save |
|---|---|---|
| Edit valid narration text | Unsaved changes; segment shows "Needs review" | `Ready` |
| Edit narration text to empty | Unsaved changes; segment shows "Needs review" | `Needs review` (not Ready) |
| Omit narration | Unsaved changes | `Intentionally omitted` |
| Restore from omission | Unsaved changes | `Ready` (if valid content) / `Needs review` (if empty) |
| Untouched generated (needs_review) content | `Needs review` | `Needs review` (unchanged — no auto-acceptance) |
| No content change | Clean | Preserves existing status |

## Backend Disposition Persistence (`vouchreel/app/narration.py`)

### `_merge_with_current()` rewritten

- **Disposition changes are now allowed** (previously rejected with "Segment omission cannot be changed in this editor").
- Effective review state is computed from content validation, **not** trusted from frontend-provided `status`:
  - Disposition → `omitted`: `ready`, no review reasons (omission is complete).
  - Disposition → `required` + valid content: `ready` (save = acceptance).
  - Disposition → `required` + empty/incomplete: `needs_review`.
  - Text changed + valid content: `ready`.
  - Text changed + empty/incomplete: `needs_review`.
  - No content change: preserve existing status.
- `save()` now passes `project_dir` to `_merge_with_current()` so `segment_content_problems()` can validate uploaded audio readability.

### Integrity preserved

- Text and disposition persisted atomically in a single `write_script()` call.
- SHA-256 stale-write protection preserved — stale writes rejected with `stale_script`.
- Segment identity (`id`, `step`), ordering, provenance, overflow, and `uploaded_audio` remain immutable.
- `script_speech_sha256()` includes `disposition` when omitted (speech no longer synthesized), so approval hashes reflect omission.
- `approval_blockers()` skips narration-text requirements for omitted segments.
- A saved script is not necessarily approved — approval remains separate and read-only.

## Frontend Changes

### Removed
- `markSegmentReady()` function from `narrationDraft.ts`
- `canMarkSegmentReady()` function from `narrationDraft.ts`
- `markReady` callback from `NarrationStudio.tsx`
- "Mark ready" button from segment editor
- "Ready to approve?" confirmation section from segment editor

### Retained
- Explicit Save (accepts valid narration)
- Revert (segment and all)
- Reload with unsaved-change confirmation
- Omit narration (with confirm dialog)
- Restore as required (with confirm dialog)
- Stale-write protection
- Dirty-state guard + `beforeunload` warning

### Modified
- `updateSegmentText()` now sets `review_state`/`status` to `needs_review` on any text change (optimistic invalidation until save).
- Omit/Restore confirm dialogs explain the consequence clearly.
- Segment badge and editor facts show `review_state` (`Omitted`/`Needs review`/`Ready`) plus disposition and omission reason.
- Summary counts update correctly after save and reload.

## Hash and Approval Integrity

- Text changes are reflected in `script_speech_sha256()` (content hash includes text).
- Disposition to `omitted` affects the speech hash, so approvals become stale when a segment is omitted/restored.
- Restoring an omitted segment cannot retain an invalid approval — hash changes invalidate it.
- Omission reasons are explanatory metadata only (no approval creation).

## Files Modified

| File | Change |
|---|---|
| `vouchreel/app/narration.py` | `_merge_with_current()` rewritten for content-validated status and disposition persistence; `save()` passes `project_dir` |
| `frontend/src/screens/narrationDraft.ts` | Removed `markSegmentReady()`/`canMarkSegmentReady()`; simplified `updateSegmentText()` |
| `frontend/src/screens/NarrationStudio.tsx` | Removed `markReady` callback, "Mark ready" button, "Ready to approve?" section; imports updated |
| `frontend/src/scripts/narrationDraft.checks.ts` | Removed `markSegmentReady`/`canMarkSegmentReady` references; updated omission test |
| `tests/test_app_narration.py` | Updated save-acceptance test; added empty-text, untouched-needs_review, omit/restore, stale-write disposition tests |
| `tests/test_narration_script.py` | Already updated in GUI-06.2.1 |
| `docs/milestones/GUI-06.2.1_NARRATION_REVIEW_SEMANTICS_OMISSION_REPORT.md` | Added §11 (GUI-06.2.2) |
| `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` | Updated GUI-06 banner and GUI06-QA-01 |

## Test Results

### Backend tests
```
tests/test_app_narration.py + tests/test_narration_script.py:     65 passed
Full narration suite (5 files):                                   148 passed
```

### Frontend checks
```
npm run build (tsc --noEmit && vite build):                       clean
npm run check:narration-draft:                                    narrationDraft checks passed
```

### New static assets
- `index-DrL-vs0g.js` (replaces `index-CubmLLy8.js`)
- `index-CG09sKih.css` (unchanged)
- `index.html` references rebuilt bundles
- Old assets `index-CZr6mqW9.js` and `index-IMYuiFwX.css` remain deleted

## Packaged WebView2 Runtime Verification

Not performed in this slice. The user indicated they will manually inspect the running application. The blank-screen bug from GUI-06.2.1 was fixed earlier (script payload now includes engine-computed `review_state`/`review_issues`), and the frontend build passes TypeScript strict mode, so there are no type errors that would cause a runtime crash.

## Remaining Limitations

- Acceptance cases in `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` remain `Planned`; no execution pass was recorded.
- Packaged WebView2 runtime verification not performed.
- Approval creation, synthesis, TTS, audio import/playback, timeline/waveform remain out of scope (GUI-06.3+).
- `examples/narration/script.yaml` user artifact left untouched (untracked).

All changes are uncommitted. Nothing was committed or pushed.