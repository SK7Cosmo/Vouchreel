# Vouchreel GUI-02.4 — Save, Validation & Error Handling: Implementation Report

**Status:** Implemented and verified (TypeScript/build clean, draft-logic harness passed, backend regression passed). No screenshots captured, per instruction — the application is to be inspected manually.
**Milestone:** GUI-02.4 (save lifecycle; depends on GUI-02.1 persistence, GUI-02.2 overview, GUI-02.3 editing)
**Branch:** `feature/build_GUI` (not merged, not pushed)
**Date:** 2026-12-31

---

## 1. Files changed

| File | Change |
|---|---|
| `frontend/src/screens/workflowDraft.ts` | Serialization of the draft back onto a clone of the raw project document (`serializeDraft`); dirty-state helpers (`draftSignature`, `isDraftDirty`); severity-aware validation (`DraftIssue.severity`: `error`/`warning`/`info`, `issuesFor`, `countIssues`); backend error mapping (`mapBackendValidationErrors`, `draftFieldFromYamlKey`) |
| `frontend/src/screens/WorkflowEditor.tsx` | Explicit Save button with saving/saved/unsaved/failed states; baseline vs draft tracking; save with `api.updateDocument(patch, document.sha256)`; stale-document banner + confirmed reload; backend 400/409/network error mapping into project/step/field messages; validation summary card; pipeline error/warning flags; field-level error/warning/info messages; dirty notification to the app |
| `frontend/src/screens/ConfirmDialog.tsx` | **New.** Accessible modal confirmation (role dialog, Escape/Cancel focus) used for navigation discard and stale reload |
| `frontend/src/screens/Workspace.tsx` | Passes `onWorkflowDirtyChange` to the editor and `navigateSection` through `onNavigate` |
| `frontend/src/App.tsx` | Guards application navigation (sidebar Dashboard/Create/workspace sections, Close project) when the editor has unsaved changes; confirm dialog with “Stay and continue editing” / “Discard changes and leave”; resets dirty state on project open/close |
| `frontend/src/api.ts` | `ApiError` now carries the backend `details` object (used for `invalid_project` field errors) |
| `frontend/src/styles.css` | Save status/head actions, validation summary, field warning/info, error/warning flags, alert actions, confirm dialog; narrow-width stacking |
| `vouchreel/app/static/**` | Rebuilt frontend bundle (tracked build output) |

No backend files, API contracts, schemas, or dependencies were changed.

## 2. Save lifecycle and draft tracking

- **Baseline + draft:** load builds both the editable draft and a saved baseline from the read model. `isDraftDirty` compares the two signatures, so editing a value and restoring it clears the dirty state; selecting another step or switching actions keeps the draft (hidden fields retained).
- **Dirty indicator:** `Saved` / `Unsaved changes` / `Saving…` / `Save failed` chip in the editor header (`role="status"`), plus a Save button disabled while saving, clean, stale, or when client errors exist.
- **Serialization:** `serializeDraft` deep-clones `document.source`, replaces only fields that differ from the baseline on the edited steps, and sends `patch: { workflow: [...] }`. Untouched project settings, cues, annotations, assertions, observe lists, narration data and any unknown keys are copied verbatim. Empty selector/text/url/transition become `null` (model semantics); numbers are written as numbers (`scroll_y` as an integer). No field is silently coerced from invalid text — validation blocks first.
- **After save:** the server-returned document becomes the new document, baseline and draft; the current step selection is clamp-preserved. A failure leaves the draft and baseline untouched.
- **Duplicate prevention:** `savingRef` plus the disabled button prevent concurrent submissions. Save success is only declared after the API response.

## 3. Validation severity and classification rationale

| Class | Presentation | Blocks save | Rules |
|---|---|---|---|
| **ERROR** | red field message (`role="alert"`), red pipeline tag, validation summary item, step badge | Yes | Only rules established by the pydantic model: unknown action; required selector for click/type/hover/select; pause 0–90; zoom 1.00–1.65; transition 0.1–2 when set; scroll distance must be a whole integer (blank is invalid for `scroll` because `scroll_y` is a required `int`) |
| **WARNING** | amber field message, amber pipeline tag, summary item | No | Model-valid but likely unintended: selector with leading/trailing whitespace; `select` with an empty option value (`select_option(value="")` may match nothing); whitespace-only text; scroll distance 0 (no page movement). Each is tied to the actual browser action handler / clearly identified uncertainty |
| **INFORMATION** | subtle field note, no summary noise | No | Actual behaviour: empty navigate URL falls back to project URL (`browser.py`); empty `type` text clears the field (`target.fill("")`); entered selectors are explicitly marked “not verified against the target page until Verification runs” |

Empty transition remains valid (project default), empty text for `type` is not an error, and no selector is ever presented as verified. Backend validation remains authoritative.

## 4. Backend error mapping and stale handling

- `ApiError.details` preserves `error.details`. `invalid_project` details with `loc: ["workflow", i, field]` map to step `i + 1` and the corresponding draft field (snake_case `scroll_y` → `scrollY`); step-level and project-level locations become step-level/project-level messages. Unmappable errors always surface as a project-level message.
- Mapped codes: `stale_document` (409) → dedicated banner and paused saving; `invalid_project` (400) → field/step mapping; `invalid_request`/`invalid_update` (400) → project-level explanation; `no_project` (409) → project-level explanation; everything else → friendly server message. No stack traces or technical dumps are displayed.
- **Stale document:** the expected `document.sha256` is always sent. On conflict the file is not overwritten, the draft is preserved, saving stays paused, and the user can either keep editing or confirm “Reload latest document”, which replaces the draft with the file on disk. There is no automatic retry and no invented merge.
- **Navigation protection:** app-level navigation asks for confirmation when the editor is dirty; the editor also registers a standard `beforeunload` guard for refresh/close.

## 5. Tests and results

```
cd frontend && npm run build
→ tsc --noEmit clean; vite build OK (40 modules)

.\.venv\Scripts\python.exe -m pytest tests/test_app_api.py tests/test_app_projects.py
  tests/test_app_persistence.py tests/test_app_jobs.py tests/test_app_workflow.py -q
→ 35 passed
```

Focused draft-logic harness (compiled `workflowDraft.ts` with the real `types.ts`, temporary harness outside the repo):

```
ALL GUI-02.4 DRAFT CHECKS PASSED
  • dirty after edit, cleared when value restored; original source not mutated
  • serialization changes only edited step/fields; assertions, observe, cues,
    unrelated steps and unknown top-level keys preserved; patch contains only workflow
  • scroll_y written as integer; cleared transition written as null; selector written
  • severity classes: required selector error; select empty text warning (not error);
    navigate empty URL info; blank scroll error; empty transition allowed; pause range error
  • backend error mapping: step+field, step-level, project-level
```

Backend regression covers the same contract used here: update persists and preserves untouched fields, stale token is refused without overwriting, invalid edits return field details, no-project conflict. Scenario-level browser checks (A–I) are left for manual inspection as requested.

## 6. Known limitations / outstanding risks

1. **No merge on conflict.** After a stale conflict the only recovery is reload (discarding local edits) or keep the draft without saving; the backend offers no merge API.
2. **Project overview refresh.** The workspace header/overview read model (`ProjectDetail`) is not refetched after a successful save; the Workflow Editor uses the refreshed document immediately, and reopening the project refreshes the overview.
3. **Hidden-field errors.** A changed invalid `scroll_y` that becomes hidden after switching to a non-scroll action is still reported (blocking save) and is shown in the step panel as a hidden-field issue, but the user must switch back to `scroll` to edit it.
4. **`beforeunload`** uses the browser’s native confirm for refresh/close; all in-app navigation uses the styled dialog.
5. **Manual visual inspection pending** (no screenshots captured per instruction), including narrow-width layout for the new save/validation/confirm UI.

---

*End of GUI-02.4 report.*
