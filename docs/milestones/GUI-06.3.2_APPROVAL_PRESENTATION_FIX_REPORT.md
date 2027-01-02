# Vouchreel GUI-06.3.2 — Approval State Presentation & Re-approval Fix Report

**Status:** Implemented (presentation fix pass)  
**Milestone:** GUI-06.3.2 (Approval State Presentation & Re-approval Fix)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** Correct approval-card presentation so it always follows the authoritative backend approval state, restore stale re-approval, simplify user-facing content, clarify Review/Approval relationship, and fix the reported visual defects. No synthesis, audio import, playback, waveform or timeline work (GUI-06.3.3 / GUI-06.4).

---

## 1. Root causes found

### 1.1 Wrong styling on the success message

The success banner rendered with `className="alert alert-success"` — but **no `.alert-success` class exists** in `frontend/src/styles.css`. `.alert`'s base style is red/pink (`border: 1px solid rgba(255,133,133,0.32); background: rgba(255,133,133,0.07); color:#ffc4c4`), so the "Narration approved" message appeared red/pink exactly as the walkthrough reported. Additionally the banner content was gated on a stale `approvalResult` snapshot: after approving, the card showed only the success branch; when the script was later edited, the badge updated to `Stale` (from the refreshed backend state) while the old success message (with `State: approved` from the snapshot) stayed on screen — green/red success styling based on an outdated snapshot.

### 1.2 Re-approval action missing in stale state

Because `{approvalResult && …}` wrapped the entire status/action rows, once an approval had succeeded the **Approve narration row was not rendered at all** until something cleared the snapshot. A stale approval therefore showed no accessible re-approve action. The button's `disabled` logic itself already allowed stale (`disabled` only when already `approved`, blockers, unsaved, or in-flight) — the missing action was purely the snapshot-gated render branch.

### 1.3 Technical identifiers in the main message

The success banner listed raw SHA-256 hashes and `State: approved` in the normal user-facing view.

---

## 2. Fixes

### 2.1 Presentation always derives from authoritative state

- `frontend/src/screens/narrationApprovalPresentation.ts` (new, pure): `approvalChip`, `approvalTone`, `approvalBannerText`, `approvalBannerKind`, `approvalBannerIcon`, `approvalButtonLabel`, `approvalActionEnabled`, `approvalActionHint`, `approvalClearNote`, `approvalRelationship`, `buildApprovalCardView`.
- The banner heading/body/kind/icon come **only** from `review.approval.state` as refreshed from the backend (`GET /api/projects/narration` via `current()`/`reloadLatest()`). No snapshot participates in styling or wording.
- `approvalBannerKind`: approved → `alert-success` (green, new class), stale → `alert-warn` (amber), invalid → `alert-error` (red), not approved → `alert-neutral` (neutral, new class). Blockers render in the red review-findings block.
- `applyState()` now clears the stale approval-result/error snapshot whenever authoritative state refreshes, so no outdated success message can survive a save/edit/reload.

### 2.2 Stale re-approval restored

- The snapshot-gated render branch is removed; status, summary, blockers and action rows always render from `review`.
- Button label: stale → **Re-approve narration**, invalid → Approve narration, approved → Already approved, not approved → Approve narration.
- `approvalActionEnabled(review, hasUnsavedScript, approving)`: enabled unless unsaved changes, in-flight approval, blockers present, or already approved. **A stale approval never prevents a new approval.** Blockers are never bypassed; digest validation untouched (backend-owned).
- `handleApprove()` awaits `api.narrationApprove()` then `reloadLatest()`; the card re-derives presentation from the refreshed state. Success is only displayed after the backend confirms (the API 200 + refreshed `approved` state).

### 2.3 Exact mandated messaging (§3)

| State | Banner heading | Body |
|---|---|---|
| approved | **Narration approved** | The current saved narration script is approved for this workflow. |
| stale | **Previous approval is stale** | The saved narration or relevant workflow content has changed since approval. Review the current script and approve it again. |
| invalid | **Previous approval is invalid** | The saved approval no longer matches the narration script. Review the current script and approve it again. |
| not approved | **Narration not yet approved** | Review the current script and approve it when ready. |

The stale banner never contains "Narration approved", "State: approved", or success styling.

### 2.4 Simplified card (§4)

Raw SHA-256 hashes and the `State:` technical line are removed from the normal user-facing view entirely (the approve response still carries them for API contract; UI does not expose them). Main card keeps: status banner, review summary counts, blockers, clear next action.

### 2.5 Review/Approval relationship (§5)

`approvalRelationship()`: no blockers + not approved → eligible for approval; no blockers + stale/invalid → eligible for re-approval; blockers → action unavailable (red findings block, disabled button, hint); approved and current → green success state, button "Already approved" disabled. The clear note reads "The saved script is eligible for re-approval." when stale, "…already approved." when current, "…eligible for approval." otherwise; blocked shows no clear note.

### 2.6 Visual checks (§6)

- `.alert-success` (green) and `.alert-neutral` added; icon colors/contrast per state.
- Card restructured: status explanation row → labelled review-summary row → blockers-or-clear row → action row (button own row under a top border, hint on its own line below).
- Sticky save bar clearance retained: `.narration-studio { padding-bottom: 110px; scroll-margin-bottom: 110px; }`.
- Narrow-window: grid stacks ≤1180px (existing), empty states column-stack ≤640px (existing) — untouched.
- Long content wraps via `alert-body` flex + `line-height` rules; `.mono` hashes removed from the main view so no overflow risk.
- No redesign of the rest of Narration Studio.

---

## 3. Lifecycle verification (§2 required behaviour)

1. Saved script edit → backend `check_approval()` returns `stale` with reasons; UI refreshes via `save()` → `applyState()` → badge `Stale`, banner amber "Previous approval is stale", button **Re-approve narration** enabled (no blockers).
2. Click → `POST /api/projects/narration/approve` → `approve_script()` writes fresh hash-bound approval for current saved script/workflow → `reloadLatest()` → badge `Approved`, banner green "Narration approved".
3. Blockers present → red findings block, button disabled, hint "Approval is blocked until the review findings above are resolved."
4. Unsaved script changes → button disabled, hint "Save your script changes before approving — unsaved text is never approved."
5. No stale success message remains after staleness (snapshot cleared on refresh; presentation derives from backend only).

Backend behaviour covered by `tests/test_app_narration.py::test_approve_narration_stale_after_script_edit` (approve → edit → stale → re-approve succeeds with updated script hash) and `::test_approval_remains_valid_after_synthesis_setting_changes`.

---

## 4. Files Changed

| File | Change |
|---|---|
| `frontend/src/screens/narrationApprovalPresentation.ts` | New pure presentation module (state matrix, banner text/kind/icon, action gating, relationship) |
| `frontend/src/screens/NarrationStudio.tsx` | Card rebuilt on module helpers; snapshot-gated branch removed; `handleApprove` drops snapshot display; `applyState` clears stale snapshot; mandated messaging; SAPI imports retained |
| `frontend/src/styles.css` | `.alert-success`, `.alert-neutral`, per-state icon spacing; approval-card rows already present |
| `frontend/src/icons.tsx` | `info` icon added for neutral banner |
| `frontend/scripts/narrationApprovalPresentation.checks.ts` | New focused checks (new) |
| `frontend/scripts/check-narration-approval-presentation.mjs` | New wrapper (new) |
| `frontend/package.json` | `check:narration-approval-presentation` script |
| `docs/milestones/GUI-06.3.2_APPROVAL_PRESENTATION_FIX_REPORT.md` | This report (new) |
| `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` | GUI-06 evidence updated honestly |

---

## 5. Tests

New focused checks `frontend/scripts/narrationApprovalPresentation.checks.ts` cover: valid approval presentation (green success, exact banner), stale presentation (amber, re-approval action visible **and enabled**), invalid (red, action enabled), not approved (neutral, action visible), blocked (action unavailable, hint, stale+blockers still unavailable), unsaved/in-flight gating, exact mandated wording (stale never says approved / State: approved), cross-state consistency of chip/tone/banner/kind/icon/label/hint, and the relationship matrix.

**Results:**
```
npm run check:narration-approval-presentation   # passed
npm run check:narration-draft / export-presentation / workflow-draft /
  presentation-draft / verification-presentation / layout-utilities / dialog-requests
# all passed
npm run build  (tsc --noEmit && vite build)    # passed
python -m pytest tests/test_app_narration.py tests/test_narration_synthesis.py tests/test_narration_script.py -q
# 143 passed
```

Full-suite result recorded separately in this session's delivery note.

---

## 6. Manual WebView2 Verification Still Required

1. Approve clean script → green success banner "Narration approved", badge Approved, button Already approved disabled.
2. Edit + save script text → amber "Previous approval is stale", badge Stale, **Re-approve narration button visible and enabled**.
3. Click Re-approve → fresh approval; badge Approved, green banner restored; hashes no longer shown in main view.
4. needs-review segment → red findings block, button disabled, hint shown; resolving and saving re-enables.
5. Unsaved edit → button disabled with save hint; saving re-enables.
6. Narrow window and long blocker text wrap without overflow; sticky save bar does not cover the Readiness tail.
7. Not-approved project → neutral banner "Narration not yet approved" with Approve narration enabled (no blockers).

---

## 7. Stop Instruction

Stop for manual WebView2 review. Do not proceed to GUI-06.3.3 (Synthesis) until reviewed.
