# Vouchreel GUI-02.5 — Integration Smoke Test & Acceptance Report

**Status:** PASS
**Milestone:** GUI-02.5 (lightweight integration acceptance for GUI-02)
**Branch:** `feature/build_GUI` (not merged, not pushed)
**Date:** 2026-12-31

---

## 1. Overall result

**PASS** — the GUI-02 slices integrate correctly across shared state, baselines, validation and persistence. Two genuine integration defects were found and fixed during this check (see §6); no backend, schema, API-contract or dependency changes were needed.

## 2. Integrated journey results

Verified against the repository's representative 11-step `examples/workflow.yaml` project through the real application runtime/API and the real compiled draft logic:

1. **Open project** — `POST /api/projects/open` succeeds; document loads with source and effective read model.
2. **Navigate to Workflow** — workspace section wiring intact from GUI-02.2; built frontend served by the application (`GET /` returns the app shell).
3. **Inspect pipeline** — all 11 ordered steps available with actions, captions and factual flags.
4. **Select multiple steps / edit across steps** — draft updates are immediate and per-step; selection switching preserves edits.
5. **Immediate draft updates** — pipeline headline/action/keyframe and validation reflect edits without a request.
6. **Validation feedback** — field, step and summary indicators derive from the same draft state; warnings/info non-blocking, errors block saving.
7. **Save all changes** — one explicit save persists multiple step edits; server returns updated document and new `sha256`.
8. **Clean dirty state** — successful save replaces draft + baseline from the confirmed response, so dirty clears and status shows Saved.
9. **Reload persistence** — re-reading the document and the save-reload backend flow confirm persisted edits and preserved untouched fields.

## 3. Cross-feature interaction results

- **A. Multiple edits and save:** backend smoke edited two steps (step 1 caption, step 4 `type` text cleared) in one save; both persisted, hash advanced, untouched steps byte-equivalent to original raw entries. Baseline update verified in draft checks.
- **B. Step-level Revert:** verified through the shared draft logic checks — reverting one edited step restores only that step, other step edits survive, workflow remains dirty, step identities untouched, no API call is made.
- **C. Full-workflow Revert:** verified that a successful save advances the baseline; subsequent edits are reverted to that latest saved state, not startup state. Multiple-save sequence covered in checks.
- **D. Validation and save:** known errors block save; warning cases do not count as errors; info never blocks; backend `invalid_project` preserves draft and maps fields (existing tests + checks).
- **E. Stale-document recovery:** external file modification produced 409 `stale_document`, no overwrite, draft preserved. Explicit reload now re-opens the project from disk so the newly loaded document (new hash/content) becomes the shared baseline for both revert actions; subsequent save with the new hash succeeds.

## 4. Critical preservation results

Confirmed by backend integration smoke and focused draft checks:

- Empty string, `null` and absent values remain distinct; `text: ""` stays `""` and survives reload; `type`/`select` empty text is valid.
- Hidden action-specific values survive action switching (draft retains all fields).
- Hidden `scroll_y` invalid/blank values are still errors for all actions, marked on the step/summary; the step panel shows the hidden-field message with a **Show field** control to reach and correct it; value is preserved, never coerced.
- Untouched project settings, cues, annotations, assertions, observe lists and narration remain intact; patch contains only `workflow`; source never mutated; unknown top-level keys are never included in the patch.
- No save/revert operation silently resets or refreshes the baseline outside confirmed save or explicit reload.

## 5. Known limitations reviewed

| Limitation | Assessment / action |
|---|---|
| Workflow overview indicators not refreshed after save | **Genuine integration defect — fixed.** After a confirmed save the editor notifies the host; `App` refreshes `ProjectDetail` via `GET /api/projects/current`, so Overview and shared workspace metadata reflect the saved state without reopening the project. Best-effort only: a refresh failure leaves the saved document authoritative and the overview refreshes on next open. |
| Hidden `scroll_y` validation / field navigation | **Acceptable with note.** Validation is visible in field, step panel, pipeline flag and summary; **Show field** reveals the input without altering the stored action. The reveal is local to the selected step (resets when leaving/returning); the error and value remain, so one click re-reveals. No further change needed. |
| Stale state after save, revert or reload | Checked. Save success clears non-stale errors and resets baseline; revert clears obsolete errors but preserves the stale explanation/conflict; explicit reload clears stale state and establishes the new baseline. **Second defect fixed:** “Reload latest document” previously re-read the cached session document via `GET /api/projects/document` while adopting the new file hash; it now re-opens the project from disk through the existing open endpoint before reading the document. |
| No merge on stale conflict; overview top-bar static “Valid project” chip | Accepted by design; backend has no merge API; no new capability introduced. |

## 6. Defects discovered and corrections made

1. **Overview/shared project state stale after successful save** (`frontend/src/screens/WorkflowEditor.tsx`, `Workspace.tsx`, `App.tsx`)
   - *Defect:* `ProjectDetail` was loaded once at project open; saving workflow edits left Overview/stat/header data showing pre-save captions/selectors.
   - *Fix:* `onSaved` callback after a confirmed save triggers a best-effort `api.current()` refresh in `App`. No optimistic update before confirmation; failure is ignored safely.

2. **Stale “Reload latest document” loaded cached document content** (`frontend/src/screens/WorkflowEditor.tsx`)
   - *Defect:* recovery called `api.document()`, which returns the session read model cached at open while computing the current on-disk hash — the local draft could be replaced by old content carrying the new hash. A later save could then overwrite the external change.
   - *Fix:* explicit reload now calls existing `api.open(document.path)` (which re-reads the file into a fresh session) followed by `api.document()`, then applies it as the new document/draft/baseline. Reload failure keeps the stale banner, draft and hash intact and shows a safe error; it never retries a save or merges.

No backend production files or API contracts were changed.

## 7. Test commands and exact results

```
cd frontend
npm run build
→ tsc --noEmit clean; vite build OK (40 modules)
  ../vouchreel/app/static/index.html 0.83 kB
  assets/index-D_m6Dx32.css 40.41 kB
  assets/index-BI2XxdU2.js 206.77 kB

cd frontend
npm run check:workflow-draft
→ ALL WORKFLOW DRAFT CHECKS PASSED

.\.venv\Scripts\python.exe -m pytest tests/test_app_api.py tests/test_app_projects.py
  tests/test_app_persistence.py tests/test_app_jobs.py tests/test_app_workflow.py -q
→ 36 passed

.\.venv\Scripts\python.exe <temp gui025_smoke.py>
→ workflow steps: 11
→ INTEGRATION SMOKE PASSED
  (application starts + serves built frontend; open → document → multi-step save →
   reload persistence/preservation → external change → 409 stale with no overwrite →
   explicit reload from disk → save with new hash)
```

No earlier test suites were re-run unnecessarily; the relevant application regression set (all `test_app_*`) was run after the two frontend-only fixes.

## 8. Remaining risks

- Overview refresh after save is best-effort/asynchronous; if `GET /api/projects/current` fails the editor still shows the confirmed saved state and the overview refreshes on next project open.
- Stale recovery intentionally discards local edits on confirmed reload (no merge available); the user is warned in the confirmation dialog.
- Hidden `scroll_y` reveal state is not persisted across step selection changes (one extra click if returning to the step).
- Visual/manual UI inspection remains for the user; no screenshots captured per instruction.

## 9. Recommendation

**Close GUI-02.** All slices (GUI-02.1 through GUI-02.5) work together across editing, validation, save, revert, stale recovery and persistence with preservation verified. The two integration defects were localized frontend fixes with no contract or backend impact. GUI-03 has not been started.

---

*End of GUI-02.5 report.*
