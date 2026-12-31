# Vouchreel GUI-02.3 — Step Configuration & Editing: Implementation Report

**Status:** Implemented and verified (build + draft-logic checks + backend regression). No screenshots captured, per instruction — the application is to be launched and inspected manually.
**Milestone:** GUI-02.3 (editable step inspector; depends on GUI-02.1 persistence foundation and GUI-02.2 overview)
**Branch:** `feature/build_GUI` (not merged, not pushed)
**Date:** 2026-12-31

---

## 1. Files changed

| File | Change |
|---|---|
| `frontend/src/screens/workflowDraft.ts` | **New.** Pure draft module: `DraftStep` type, `WORKFLOW_ACTIONS`, `toDraftSteps`, immutable `updateDraftStep`, `validateDraftStep`/`issueFor`, action-relevance helpers |
| `frontend/src/screens/WorkflowEditor.tsx` | Read-only detail panel replaced by `StepEditor`; pipeline now renders from the draft (action, headline, keyframe, validation flag update immediately); read-only groups (assertions, cues, annotations, observe, narration offset) retained below the form |
| `frontend/src/styles.css` | +~110 lines: `.workflow-form`, `.workflow-field*`, `.workflow-field-grid`, `.workflow-toggles`/`.workflow-toggle`, `.workflow-flag-warn`, `.workflow-detail-badges`; reuses `.input`, `.field-help`, chips/mini-tags and existing breakpoints |
| `vouchreel/app/static/**` | Rebuilt frontend bundle (tracked build output, per GUI-01 convention) |

No backend files, API contracts, schemas, or dependencies were changed. No save/update call is wired: `api.updateDocument` exists only as its GUI-02.2 typed definition (verified by search — two matches, both in `api.ts`).

## 2. Editing behaviour and supported fields

The selected-step panel is now a focused configuration form. Supported editable properties, with controls:

| Field | Control | Model semantics honoured |
|---|---|---|
| Action | `<select>` over the seven model actions | `navigate click type scroll hover wait select` (`config.py:91`) |
| Selector | mono text input | shown for `click/type/hover/select` only |
| Text | textarea (2 rows) | shown for `type/select`; empty is allowed (clear-field, as in the bundled example) |
| URL | mono text input | shown for `navigate` only |
| Scroll Y | number input, step 50 | shown for `scroll` only; unrestricted integer in the model |
| Caption | textarea (2 rows) | always shown |
| Chapter | text input | always shown |
| Pause | number input, step 0.5 | 0–90 seconds |
| Zoom | number input, step 0.05 | 1.00–1.65 |
| Transition | number input, step 0.1 | empty = project default (help text shows the actual default, e.g. "0.7s"); 0.1–2 when set |
| Highlight | checkbox | |
| Keyframe | checkbox | |

Changes apply immediately to the draft: the pipeline node badge, headline and keyframe flag, and the panel header all reflect the edit without any request. The form is inside `<form onSubmit={preventDefault}>`, so Enter in a text field cannot trigger a navigation/reload (there is no save button in this slice).

## 3. Action-specific field behaviour

- Relevance is derived from the actual model rules (`actionNeedsSelector/Text/Url/Scroll` in `workflowDraft.ts`, mirroring `config.py:116-120`).
- The draft always carries **every** editable field for every step. Switching the action select only changes which controls are visible; hidden values are retained verbatim and reappear intact when switching back. This is covered by an automated check (§6).
- Common fields (caption, chapter, pause, zoom, transition, highlight, keyframe) are shown for every action.

## 4. Draft-state and data-preservation approach

- On document load, `toDraftSteps(document.workflow)` builds the draft from the **effective** (model-validated) read model. Null strings become `""`; numbers become their raw text form (`zoom 1.4` → `"1.4"`, `transition null` → `""`). Numeric fields stay as typed text throughout editing, so input is never silently rewritten — an invalid number shows a validation message instead of being replaced by a default.
- Edits are immutable: `updateDraftStep` returns a new array, patches only the target step (preserving its `index` identity), and leaves other steps reference-identical. Editing one step cannot mutate another, and the loaded document is never modified.
- The draft contains **only** the twelve supported fields. Cues, annotations, assertions, observe lists, narration and all project-level settings remain solely in the effective read model (`document.workflow` / `document.project`) and `document.source`. They are rendered read-only and are structurally incapable of being altered by this editor — preservation is by construction, not by copying.
- No request is made during editing (verified in §6). GUI-02.4 will serialize the draft back onto a copy of `document.source` and call the existing `api.updateDocument`.

## 5. Validation behaviour

`validateDraftStep` implements only rules the pydantic model establishes; it never modifies input and the backend remains authoritative at save time:

| Rule | Source |
|---|---|
| Unknown action → "Choose a workflow action." | `Action.action` literal |
| `click/type/hover/select` with blank selector → field error + panel "N to check" chip + pipeline "check" flag with the message as tooltip | `config.py:116` |
| Pause outside 0–90 or non-numeric | `config.py:101` |
| Zoom outside 1.00–1.65 or non-numeric | `config.py:102` |
| Transition non-empty and outside 0.1–2 | `config.py:104` |
| Scroll Y non-empty and non-integer | `config.py:95` (int type) |

Deliberately **not** validated: empty `text` for `type/select` (the model only rejects `None`, and the bundled example legitimately clears a search field with `""`), and empty `url` for `navigate` (the model does not require it). Errors render under their field (`role="alert"`), are summarised in an amber header chip, and flagged per pipeline node. Nothing is auto-corrected.

## 6. Tests and results

There is no frontend unit-test runner in this repository and adding one would require a new dependency, so draft behaviour was verified by compiling the pure module and executing assertions against it (temporary harness outside the repo, removed afterwards):

```
npx tsc src/screens/workflowDraft.ts --module commonjs …   → compiled clean
node check.cjs                                            → ALL DRAFT CHECKS PASSED
  • null → "" mapping; number formatting; transition null → ""
  • editing step 2 leaves step 1 values and identity intact; original array unmutated
  • action switch (type→wait→type) preserves hidden selector/text/caption
  • validation: valid steps pass; missing selector, pause/zoom/transition ranges,
    non-integer scroll, unknown action all flagged; empty text and empty
    transition correctly allowed
```

Build and regression:

```
cd frontend && npm run build
→ tsc --noEmit clean; vite build OK (39 modules)

.\.venv\Scripts\python.exe -m pytest tests/test_app_api.py tests/test_app_projects.py tests/test_app_persistence.py tests/test_app_jobs.py tests/test_app_workflow.py -q
→ 35 passed

grep updateDocument frontend/src → only the api.ts definition (no call sites)
```

Note: types-only imports made the compiled module self-contained; the checks exercise the exact shipped logic (`workflowDraft.ts`), not a copy.

## 7. Known limitations / follow-up for GUI-02.4

1. **No persistence yet (by design).** Edits live only in component state; reloading the app or switching projects discards them without warning. GUI-02.4 owns: save button + dirty indicator, serializing draft steps onto a copy of `document.source` (applying the null/empty semantics: empty transition → remove/`None`, empty selector/text/url → `None` where the raw document had none), the `documentSha256` stale-token flow, backend 400 field-error mapping onto fields, and discard protection (navigation guard / confirm on project switch and close).
2. **Step add/remove/reorder** are not in this slice (they were scoped to GUI-02.3's report as follow-ups in 02.2; the current slice covers configuring existing steps). The draft helper is ready for them (`index` is preserved on patch; a future slice must decide re-indexing).
3. **Project-level settings** (branding, visuals, audio, capture, opening/closing) remain read-only here; the transition help text reads the project default from the read model but does not edit it.
4. **Cues/annotations/assertions/narration** remain read-only by design (§4); whether they become editable belongs to their own workspaces (Presentation/Narration).
5. **No live browser verification was performed in this slice**, per instruction to capture no screenshots and leave manual inspection to the user. The manual-inspection path: open any project → Workflow Editor → edit fields (including switching an action and switching back) → confirm pipeline/fidelity updates and that no network save occurs.
6. Numeric inputs use native `type=number` steppers; on narrow widths they stack via the existing 640 px breakpoint.

---

*End of GUI-02.3 report.*
