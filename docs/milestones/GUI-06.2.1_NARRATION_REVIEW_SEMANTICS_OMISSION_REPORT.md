# Vouchreel GUI-06.2.1 — Narration Review Semantics & Intentional Omission Report

**Status:** Implemented — auditable narration review semantics (Ready is derived from current content, never trusted from stored status) plus safe, backward-compatible intentional omission.
**Milestone:** GUI-06.2.1 (Narration review semantics and intentional omission)
**Branch:** `feature/gui-06-narration-studio`
**Date:** 2027-01-01
**Scope:** Narration script workspace only. Approval creation, voice/TTS selection, synthesis, audio import, timeline data, playback and waveform rendering are **not implemented** and remain reserved for later work (GUI-06.3 and beyond). All changes are uncommitted; nothing was committed or pushed.

---

## 1. Root cause

Recon confirmed the stored `ScriptSegment.status` field was trusted and presented as `Ready` even when the segment's current content failed the narration completeness requirements. The user artifact `examples/narration/script.yaml` demonstrates the bug: segment `seg-002` has empty `text: ''` but `status: ready` and empty `review_reasons`. The engine's `approval_blockers` still caught empty content at approval time, but the GUI presented the segment as Ready, and saved review/summary did not invalidate `ready` on text edits. Review, script validation and approval were not kept honest across edits.

## 2. Problem statement (GUI-06.2.1)

A segment must never be presented as Ready when its current content fails the narration completeness requirements:

- Drafted/not reviewed → `needs_review`; text entered but not reviewed → `needs_review`.
- Valid text explicitly reviewed → `ready`; reviewed text subsequently edited → `needs_review`.
- Reviewed text deleted with no uploaded audio → `needs_review`.
- Valid uploaded audio explicitly reviewed → `ready`; reviewed audio changed/removed → `needs_review`.
- Editing/removing narration text invalidates previous review; uploaded-audio changes also invalidate; explicit review resolution remains separate.
- Backend validation and frontend display must agree; existing approval checks remain authoritative; invalid content must not appear ready or be treated as approved/reviewed.

Summaries must count genuinely ready/needs-review segments, exclude invalid-content segments from ready counts, keep approval blockers visible separately, and say saves/review/approval are distinct concepts.

## 3. Compatibility decision

A **safe additive, same-version schema extension** was established and implemented:

- `ScriptSegment.disposition` (`"required" | "omitted"`, default `"required"`) and `ScriptSegment.omission_reason` (optional) were added.
- Legacy scripts that omit these keys round-trip unchanged: `dump_script` omits `disposition`/`omission_reason` when they carry their defaults, so existing `script.yaml` files and CLI output are byte-stable for required segments.
- Old scripts default to `required` and are never silently reinterpreted as omitted.
- `script_speech_sha256` includes `disposition` only when `disposition == "omitted"` (omission changes whether speech is synthesized, so it must affect the hash). Required segments without an omission key hash identically to legacy, so existing approvals remain valid.
- The `NarrationScript`/`ScriptSegment` Pydantic models remain strict (`extra="forbid"`); old scripts load without modification.
- CLI `narration draft`/`review`/`approve` behavior is unchanged for existing scripts; the review payload now carries `disposition`, `omission_reason`, `review_state` and `review_issues` per segment plus an `omitted` summary bucket.

No existing scripts, CLI workflows, or engine contracts were broken (see §7 verification).

## 4. Backend design

### `vouchreel/narration_script.py`

- Added constants `REASON_MISSING_NARRATION_TEXT`, `REASON_UPLOADED_AUDIO_MISSING`, `DISPOSITION_REQUIRED`, `DISPOSITION_OMITTED`, `OMISSION_REASONS`.
- `ScriptSegment` gained `disposition` and `omission_reason` with model validation: omitted segments use status `ready` with no review reasons; `omission_reason` is only valid when `disposition == "omitted"`.
- `_script_document()` drops additive defaults at serialization so required segments keep their pre-omission YAML shape.
- `script_speech_sha256()` records `disposition` only for omitted segments.
- New helpers:
  - `segment_has_uploaded_audio(segment, project_dir)` — uploaded audio present and readable.
  - `segment_content_problems(segment, project_dir)` — why a required segment cannot satisfy completeness rules (empty text + no usable audio, or missing/unreadable uploaded audio). Omitted segments return no problems.
  - `segment_review_state(segment, project_dir)` — effective state: `omitted` for omitted segments; otherwise `needs_review` when stored status is `needs_review` or content problems exist; otherwise `ready`.
  - `segment_review_issues(segment, project_dir)` — reasons explaining the effective state.
- `approval_blockers()` skips narration-text requirements for omitted segments (they have no narration to require) and no longer double-counts unreadable audio.
- `review_script()` now emits `disposition`, `omission_reason`, `review_state`, `review_issues` per segment and `ready`/`needs_review`/`omitted` summary buckets computed from effective review state (not stored `status`).

### `vouchreel/app/narration.py`

- `_review_segment()` and `_candidate_review()` now use effective `review_state`/`review_issues` and compute summary from effective state, adding the `omitted` bucket.
- Save merge: editing narration text invalidates previous explicit review — the segment returns to `needs_review` with `review_reasons: ["narration_text_edited"]` until re-reviewed. Disposition and omission_reason are preserved from disk and cannot be changed in this editor (consistent with the no-add/remove/reorder rule).
- `segment_disposition`/`omission_reason` changes are rejected as unsupported edits, preserving identity and explicit omission decisions through save/reload.

### `vouchreel/narration.py` (synthesis path)

No changes required: `synthesize_project` already iterates segments and skips `segment.uploaded_audio` for uploaded audio and requires non-empty text for generated segments; omitted segments are excluded from synthesis by the completeness rules at the approval/review layer and remain distinct from `needs_review`. No TTS/import/playback/timeline/waveform work was added.

## 5. Frontend design

### `frontend/src/types.ts`

`NarrationSegment` gained `disposition`, `omission_reason`, `review_state` and `review_issues`. `NarrationReview.summary` gained `omitted`.

### `frontend/src/screens/narrationDraft.ts`

- `updateSegmentText()` invalidates review on text change (ready → `needs_review` with `narration_text_edited`), mirroring the backend merge.
- `markSegmentReady()` sets `review_state: "ready"` and clears `review_issues`.
- `omitSegment()` / `restoreSegment()` flip `disposition` between `required` and `omitted`; omitted segments keep identity, become `review_state: "omitted"`, clear review reasons, and restore to `needs_review` with `narration_required`.
- `canOmitSegment()` — true for any required segment (omission is independent of review state).
- `canRestoreSegment()` — true for omitted segments.
- `validNarrationContent()` / `emptyReadyTextWarning()` / `omissionReasonChoices()` added.
- Focused checks extended (`npm run check:narration-draft` passes).

### `frontend/src/screens/NarrationStudio.tsx`

- Segment list badge and editor facts show `review_state` (`Omitted`/`Needs review`/`Ready`) plus disposition and omission reason.
- Required segments show current review state; mark-ready only when valid content exists; text edit explains invalidation.
- Omitted segments render an explicit "Intentionally omitted" card ("No narration will be spoken for this step… explicit and reversible … excluded from synthesis") with a reversible "Restore as required" action; omission never looks like an error/failed state.
- A confirm dialog guards omit/restore.
- Review summary chips show `ready` / `omitted` / `needs_review`; readiness detail lists all three counts.
- Approval, blockers, mapping, dirty guard, beforeunload, prompt association and no-dead-controls are preserved.

## 6. Tests

Added (without weakening existing tests):

- `tests/test_narration_script.py`: empty ready text → effective `needs_review`; valid ready text stays ready; needs_review persists with text; missing uploaded audio → `needs_review`; omitted segment complete and excluded from approval blockers; summary counts ready/needs_review/omitted; legacy script without disposition defaults to required; omission changes the speech hash while legacy does not.
- `tests/test_app_narration.py`: saving a text edit invalidates previous review (`ready` → `needs_review`, `narration_text_edited`); needs_review recorded for unreviewed text.
- Existing summary-equality assertions updated to include `omitted: 0` (assertion strength preserved, not weakened).
- `frontend/scripts/narrationDraft.checks.ts`: omission/restore/reversal, valid content, mark-ready-after-edit dirty state.

Existing suites pass: `tests/test_narration_script.py`, `tests/test_app_narration.py`, `tests/test_narration.py`, `tests/test_narration_synthesis.py`, `tests/test_narration_alignment.py` (140 passed); full `tests/` suite 1002 passed / 6 skipped / 1 pre-existing unrelated failure (`test_source_example_contains_only_canonical_files` — caused by the untracked `examples/narration/` user artifact, not this change).

## 7. Verification

- `python -m pytest tests/test_narration_script.py tests/test_app_narration.py tests/test_narration.py tests/test_narration_synthesis.py tests/test_narration_alignment.py` → 140 passed.
- Full `python -m pytest tests/` → 1002 passed, 6 skipped, 1 pre-existing unrelated failure (`examples/` directory contents check; untracked user artifact `examples/narration/script.yaml` was not touched).
- `npm run build` (`tsc --noEmit && vite build`) → clean; static assets regenerated (`index-CubmLLy8.js`, `index-CG09sKih.css`), `index.html` references the rebuilt bundles.
- `npm run check:narration-draft` → `narrationDraft checks passed`.

Rendered WebView2/browser verification is identified separately if unavailable (not run in this slice).

## 8. Limitations / scope boundaries

- Approval creation is not implemented; approval remains read-only and hash-bound. Omission does not create an approval.
- No SAPI/Kokoro/TTS/synthesis/audio import/playback/timeline/waveform controls were added.
- No arbitrary add/remove/reorder of segments; identity/order/mapping/provenance preserved.
- The `examples/narration/script.yaml` user artifact (demonstrates the original Ready/blank bug) was left untouched per instructions; it is untracked and unrelated to the implementation.
- Acceptance cases in `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` remain `Planned`; no execution pass was recorded.

## 9. Related documents

- `docs/milestones/GUI-06.1_NARRATION_STUDIO_FOUNDATION_REPORT.md`
- `docs/milestones/GUI-06.2_NARRATION_SCRIPT_DRAFTING_EDITING_REPORT.md`
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` (§8 GUI-06 updated; cases remain `Planned`)

---

## 10. GUI-06.2.2 — Blank-Screen Runtime Investigation (post-GUI-06.2.1)

### Symptom

Clicking Narration Studio in the packaged Vouchreel desktop application produced a completely blank dark screen. The desktop window and background rendered, but the application interface disappeared.

### Root cause

A frontend/backend shape mismatch introduced in GUI-06.2.1 caused an uncaught TypeError during the first render of `NarrationStudio`, which — with no React error boundary in `App.tsx` — unmounted the entire application tree, resulting in a blank screen.

The mismatch was in `NarrationService._state_for()` (and `draft()`/`preview()`). The `script` payload returned by `script.model_dump(mode="json")` included `disposition` and `omission_reason` (new `ScriptSegment` fields) but **not** `review_state` or `review_issues`. Those two fields are engine-computed (produced by `segment_review_state()` / `segment_review_issues()`) and appear in the `review` payload from `review_script()`, but they are not fields on `ScriptSegment`. The frontend reads `selected.review_state` and `selected.review_issues.length` from `script.segments` (line ~791 of `NarrationStudio.tsx`), so `selected.review_issues` was `undefined`, and accessing `.length` threw:

```
TypeError: Cannot read properties of undefined (reading 'length')
```

This only manifested when a saved `narration/script.yaml` existed (new projects with no script rendered the empty state, where `script` is null).

### Fix

1. Added `review_state` (`Literal["ready","needs_review","omitted"] | None`, default `None`) and `review_issues` (`list[str]`, default `[]`) as Optional fields on `ScriptSegment`. They are accepted in JSON round-trips (so the server payload can be echoed back on `save()`) but are **stripped from YAML serialization** by `_script_document()` so they are never persisted to `script.yaml`.

2. Added `NarrationService._enrich_script_with_review(script_payload, review)` which copies `review_state` and `review_issues` from matching review segments into script segments. Applied in `_state_for()`, `draft()`, and `preview()` so every script payload sent to the frontend includes computed review state.

3. Frontend `NarrationStudio.tsx` continues reading `selected.review_state` and `selected.review_issues` from `script.segments`, now always defined.

### Verification

- `python -m pytest tests/test_app_narration.py tests/test_narration_script.py` → 57 passed.
- Narration engine suite (`test_narration*.py`) → 140 passed.
- `npm run build` → clean; `npm run check:narration-draft` → passed.
- `index.html` references the rebuilt bundles (`index-CubmLLy8.js`, `index-CG09sKih.css`).
- All changes remain uncommitted.

---

## 11. GUI-06.2.2 — Simplified Narration Save & Acceptance Lifecycle

### Objective

Simplify Narration Studio so saving valid narration is the user's explicit acceptance. Removed the separate `Mark ready` action — saving valid required narration persists it as `Ready`, and saving an intentional omission persists it as complete.

### Root causes addressed

1. **Redundant review action:** The `Mark ready` button required users to perform a separate review step after already authoring and saving narration text. This contradicted the product principle that saving valid narration is acceptance.
2. **Backend rejected disposition changes:** `vouchreel/app/narration.py::_merge_with_current()` rejected `disposition`/`omission_reason` changes, making the frontend's Omit/Restore actions non-functional.
3. **Frontend trusted stored status:** The UI presented `Ready` based on stored `status` rather than validating content on save, allowing empty required narration to appear as Ready.

### New save/review semantics

| Action | Before save (draft) | After successful save |
|---|---|---|
| Edit valid narration text | Unsaved changes, shows "Needs review" | `Ready` |
| Edit to empty text | Unsaved changes, shows "Needs review" | `Needs review` (not Ready) |
| Omit narration | Unsaved changes | `Intentionally omitted` |
| Restore from omission | Unsaved changes | `Ready` (if valid) / `Needs review` (if empty) |
| Untouched generated content | `Needs review` | `Needs review` (unchanged) |

### Backend disposition persistence (`vouchreel/app/narration.py`)

- `_merge_with_current()` now **allows** `disposition`/`omission_reason` changes (previously rejected).
- Effective review state is computed from content validation, **not** trusted from frontend-provided `status`:
  - Disposition → `omitted`: `ready`, no review reasons (omission is complete).
  - Disposition → `required` + valid content: `ready` (save = acceptance).
  - Disposition → `required` + empty/incomplete: `needs_review`.
  - Text changed + valid content: `ready`.
  - Text changed + empty/incomplete: `needs_review`.
  - No content change: preserve existing status.
- Text and disposition are persisted atomically in a single `write_script` call.
- SHA-256 stale-write protection preserved — stale writes are rejected with `stale_script`.
- Segment identity (id, step), ordering, provenance, overflow, and uploaded_audio remain immutable.

### Hash and approval integrity

- Text changes are reflected in `script_speech_sha256()` (content hash includes text).
- Disposition changes affect `script_speech_sha256()` when `disposition == "omitted"` (speech no longer synthesized).
- `approval_blockers()` skips narration-text requirements for omitted segments.
- A saved script is not necessarily approved — approval remains separate and read-only.
- Omitted segments are complete for narration requirements but excluded from synthesis.

### Frontend changes

- **Removed:** `markSegmentReady()` function, `canMarkSegmentReady()` function, `markReady` callback, "Mark ready" button, "Ready to approve?" confirmation section.
- **Retained:** Explicit Save, Revert, Reload with unsaved-change confirmation, Omit narration, Restore as required, stale-write protection, dirty-state guard, `beforeunload` warning.
- `updateSegmentText()` sets `review_state` to `needs_review` on any text change (optimistic invalidation until save).
- Omit/Restore confirm dialogs explain the consequence (no spoken narration / returns to requiring narration).
- Segment list badge and editor facts show `review_state` (`Omitted`/`Needs review`/`Ready`) plus disposition and omission reason.
- Summary counts update correctly after save and reload.

### Files modified

- `vouchreel/app/narration.py` — `_merge_with_current()` rewritten for content-validated status and disposition persistence; `save()` passes `project_dir` to merge.
- `frontend/src/screens/narrationDraft.ts` — Removed `markSegmentReady()` and `canMarkSegmentReady()`; simplified `updateSegmentText()` to always invalidate on text change.
- `frontend/src/screens/NarrationStudio.tsx` — Removed `markReady` callback, `Mark ready` button, and "Ready to approve?" section; imports updated.
- `frontend/src/scripts/narrationDraft.checks.ts` — Removed `markSegmentReady`/`canMarkSegmentReady` assertions; updated omission test to use `updateSegmentText` directly.
- `tests/test_app_narration.py` — Updated `test_saving_text_edit_invalidates_previous_review` to `test_saving_valid_text_edit_accepts_as_ready`; added `test_saving_empty_text_keeps_needs_review`, `test_untouched_needs_review_segment_stays_needs_review_on_save`, `test_saving_text_edit_from_needs_review_accepts_valid_text`, omission/restore tests, stale-write protection for disposition changes.
- `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` — GUI-06 section updated.

### Verification

- `python -m pytest tests/test_app_narration.py tests/test_narration_script.py` → 65 passed.
- Full narration suite → 148 passed.
- `npm run build` → clean; `npm run check:narration-draft` → passed.
- New static assets generated (`index-DrL-vs0g.js`, `index-CG09sKih.css`); `index.html` references rebuilt bundles.
- All changes remain uncommitted.

### Remaining limitations

- Acceptance cases remain `Planned`; no execution pass was recorded.
- Packaged WebView2 runtime verification not performed in this slice.
- Approval creation, synthesis, TTS, audio import/playback, timeline/waveform remain out of scope (GUI-06.3+).
