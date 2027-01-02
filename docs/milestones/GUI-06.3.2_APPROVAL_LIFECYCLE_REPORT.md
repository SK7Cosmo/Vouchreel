# Vouchreel GUI-06.3.2 — Narration Approval Lifecycle & Integrity Report

**Status:** Implemented  
**Milestone:** GUI-06.3.2 (Narration approval lifecycle & integrity)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** GUI-based narration approval in Narration Studio, correction of the approval/synthesis-configuration coupling, SAPI5 speech-default refinement, and approval-card UI polish. Synthesis itself, audio import, playback, waveform and timeline editing remain out of scope (GUI-06.3.3 / GUI-06.4).

---

## 1. Executive Summary

GUI-06.3.2 makes narration approval available entirely through the GUI and corrects its relationship to synthesis settings:

- **Approval accepts narration content** (saved script text/mapping + workflow identity). Editing text or relevant workflow identity makes approval `stale`; blockers reject approval; a tampered approval document is `invalid`.
- **Synthesis configuration determines how approved content is rendered.** Changing WPM, volume, voice or model/speaker settings no longer invalidates approval of unchanged text. Instead it changes the synthesis settings digest and the per-segment synthesis key, so previously generated audio becomes stale and is regenerated rather than reused.
- The frontend never constructs approval records. `POST /api/projects/narration/approve` triggers the backend-owned `approve_script()` contract against the saved script only (unsaved edits can never be approved).

No approval, synthesis, audio-import, playback, waveform or timeline functionality beyond approval was implemented in this slice.

---

## 2. Architectural Correction — Decoupling Approval from Synthesis Configuration

### 2.1 Investigation findings (before the change)

- `check_approval(project, script, tts=...)` added a `stale` reason ("approved TTS settings have changed") **only when a caller explicitly passed `tts`**. All core callers — `review_script()`, `synthesize_project()`, render preflight (`app/rendering.py`), narration alignment — already called it without `tts`, so approval freshness in the engine core was already content-bound. The coupling was real but confined to (a) the explicit-parameter contract and its tests, and (b) the GUI service added in the first GUI-06.3.2 pass, which passed the saved TTS config into both `approve_script()` and `check_approval(tts=...)`.
- `synthesize_project()` rendered using `approval.tts` (the snapshot recorded at approval time), ignoring the project document's `tts` saved by GUI-06.3.1. Under the old coupling that was consistent (change settings ⇒ re-approve ⇒ new snapshot), but it is exactly the friction this milestone removes.
- Audio freshness was already independent of approval: `_cache_hit()` and the per-segment `synthesis_key` bind text + engine/provider/voice/options + `settings_sha256`. Changing synthesis settings already produced a cache miss — provided synthesis actually used the new settings.

### 2.2 New digest responsibilities

| Identity | Bound to | Invalidated by |
|---|---|---|
| **Approval identity** (`approval.json`: `script_sha256`, `workflow_sha256`, covered by `approval_sha256`) | Saved script speech content/mapping (`script_speech_sha256`) and workflow identity (`workflow_identity_sha256`); document integrity via `approval_sha256` | Script text/mapping edits, workflow-identity changes, tampering (`invalid`) |
| **Synthesis configuration identity** (`TtsConfig.settings_sha256`, `tts_settings_sha256()`) | Engine, provider_spec, voice, options (rate/volume), and sherpa model_dir/speaker_id/lexicon when set | Any WPM/volume/voice/model change |
| **Audio freshness identity** (per-segment `synthesis_key` in `narration/audio.json`) | Segment text + full synthesis configuration identity | Text edits **or** synthesis-configuration changes ⇒ cache miss ⇒ regeneration |

`settings_sha256` was **not** removed from any digest. It remains in `TtsConfig`, in the approval document snapshot, and in every `AudioEntry`/`synthesis_key`. What changed is only which checks *gate on* it: approval freshness no longer does; audio freshness still does.

### 2.3 Changes made

**`vouchreel/narration_script.py`**
- `check_approval()`: the `tts` parameter is retained for signature backward compatibility but no longer contributes a `stale` reason. Docstring records the decoupled semantics and why legacy approvals are not weakened (their `approval_sha256` still covers the recorded snapshot; script/workflow digests still gate validity).
- `approve_script()`: docstring clarifies `tts` is recorded as the synthesis-configuration snapshot at approval time, not a freshness gate.
- New `project_tts_config(project, project_dir)`: converts the project document's `NarrationTtsConfig` to a validated `TtsConfig` with recomputed digest; invalid stored config raises `NarrationScriptError` (no silent fallback).
- New `resolve_synthesis_tts(project, approval, project_dir)`: current project synthesis configuration wins; the legacy approval snapshot is the fallback for projects without project-level `tts`.

**`vouchreel/narration.py`**
- New public `synthesis_key_for(text, tts) -> (text_sha256, synthesis_key)` — extracted verbatim from the inline computation in `synthesize_project()`; this is the audio-freshness identity.
- `synthesize_project()` now resolves its TTS configuration via `resolve_synthesis_tts()` instead of unconditionally using `approval.tts`. Projects with project-level `tts` (all GUI-06.3.1+ projects) render with current settings without re-approval; legacy CLI projects without project `tts` behave exactly as before via the approval snapshot. The missing-configuration error now names both sources while preserving the existing "does not record an explicit TTS engine" guidance substring.

**`vouchreel/doctor.py`**
- `tts_diagnostics()` resolves the effective synthesis configuration the same way (project first, snapshot fallback) so diagnostics describe the voice/engine synthesis would actually use.

**`vouchreel/app/narration.py`**
- `approve_narration()` records the saved project synthesis configuration as the approval snapshot (CLI/doctor compatibility), then returns `check_approval()` **without** `tts`. Response adds `synthesis_settings_sha256` (same value as `settings_sha256`, kept for compatibility).

### 2.4 Backward compatibility

- Approval file format unchanged (`schema_version: 1`, same fields). Existing approvals load, verify (`approval_sha256` covers the snapshot), and remain valid on script/workflow identity — exactly as core callers already treated them.
- Tampering with a recorded snapshot still yields `invalid` (approval digest mismatch and/or `settings_sha256` validation), covered by test.
- AN-1 approvals with no `tts` remain valid; synthesis then requires a project-level `tts` (new capability) with the existing explicit error otherwise.
- CLI `narration approve --engine/--voice/--option …` is unchanged; the snapshot it writes is now a fallback rather than the synthesis source of truth when project `tts` exists. CLI projects without project `tts` are unaffected.
- Callers passing `tts=` to `check_approval()` keep working (parameter accepted, ignored for freshness). The two existing tests that asserted the old coupled `stale` behaviour were updated to the corrected semantics.

---

## 3. Scope A — SAPI5 Speech Defaults (GUI-06.3.1 correction carried over)

- Rate (WPM) pre-fills with the pyttsx3/provider default **200 WPM** and volume with **1.0 (0–1 gain)** when no explicit option is set; both remain editable and unset options are not sent to the backend (backend semantics unchanged).
- Hints display units and whether the shown value is the provider default or explicitly set ("Provider default 200 words per minute (0 to 500)"). Revert restores last saved values; per-engine draft values survive engine switching; save/reload persists values.
- Constants moved to `frontend/src/screens/narrationDraft.ts` (`SAPI5_DEFAULT_RATE_WPM`, `SAPI5_DEFAULT_VOLUME`) so they are covered by `narrationDraft.checks.ts`.

---

## 4. Backend Approval Lifecycle

**Service:** `NarrationService.approve_narration()` (`vouchreel/app/narration.py`)
- Loads the saved script from the locked active-project session; rejects `narration_script_missing` when absent.
- Runs real engine validation (`approval_blockers()`); rejects `narration_approval_blocked` with `details.blockers` when blockers exist (needs_review/empty required segments, mapping errors; omitted segments are skipped by the engine rule).
- Records the saved synthesis configuration snapshot via `approve_script(session_path, tts=tts)`.
- Returns authoritative `check_approval()` state (content-bound), script/workflow SHA-256, and snapshot synthesis digest.
- Stale-document protection is inherited from the session lock and the existing `save()` `scriptSha256` token flow; approval always operates on the saved file, never on a frontend candidate.

**API:** `POST /api/projects/narration/approve` (`vouchreel/app/api.py`) — body `{}`, standard `AppError` shapes on failure. No frontend-constructed approval record is accepted anywhere.

**Lifecycle semantics**

| Situation | Result |
|---|---|
| No saved script | `400 narration_script_missing` |
| Blockers exist | `400 narration_approval_blocked` (+ blocker list) |
| Clean saved script | `approved`; snapshot recorded |
| Script text/mapping edited after approval | `stale` — content binding intact |
| WPM / volume / voice / model changed after approval | `approved` (unchanged); synthesis digest + synthesis key change ⇒ audio stale |
| Workflow identity changed | `stale` |
| Approval file tampered | `invalid` |
| No approval file | `not_approved` |
| Omitted segment, empty text | Not a blocker |

---

## 5. Frontend Approval Experience & UI Polish

The read-only Approval placeholder is replaced by a distinct Approval card in the Narration Studio sidebar. Defects from the WebView2 screenshots are corrected by restructuring into separate rows (previously the approval classes had **no CSS at all**, causing the stale explanation to collide with the button):

1. **Status row** — state chip in the card head plus a dedicated explanation line: *Approved…* / *Previous approval is stale. \<backend reasons\> Approving below creates a fresh approval…* / *Previous approval is invalid…* / *Not approved yet…*
2. **Review-summary row** — labelled segment counts (total / ready / omitted / needs review / mapping incomplete).
3. **Blockers row** — actual backend blockers with resolution guidance, **or** a distinct green "No blockers. The saved script is eligible for approval." note. "No blockers" (eligible), "Stale" (previous approval no longer applies) and the approve action are never conflated.
4. **Action row** — full-width-separated **Approve narration** button (own row, top border) with the contextual hint on its own line below: save-first, resolve-blockers, already-approved, or fresh-approval guidance. Disabled for unsaved script changes, blockers, in-progress, or already-approved.
5. **Result** — backend-confirmed success alert with state and script/workflow/synthesis-at-approval SHA-256 values; copy now states approval does not lock synthesis settings.
6. **Sticky save bar** — `.narration-studio` gains `padding-bottom`/`scroll-margin-bottom` so the sticky `EditorActionBar` no longer obscures the last content.

Copy throughout the studio was corrected where it claimed TTS changes invalidate approval (purpose text, editor help, readiness note, workspace lede). Unsaved edits disable approval; approval state refreshes after script/TTS saves via the existing state reload.

**Export integration:** `narrationBlockerExplanation()` already directs `not_approved`/`stale`/`invalid` to GUI approval in Narration Studio with the CLI retained as fallback (unchanged this pass; checks updated previously). Synthesis/import/mapping guidance remains CLI-only, and existing rendered videos stay available regardless of approval state.

---

## 6. Files Changed

| File | Change |
|---|---|
| `vouchreel/narration_script.py` | `check_approval` decoupled from `tts` (param kept, ignored for freshness); `approve_script` docstring; new `project_tts_config()` / `resolve_synthesis_tts()` |
| `vouchreel/narration.py` | New `synthesis_key_for()`; `synthesize_project()` resolves current synthesis config (project first, snapshot fallback); error wording |
| `vouchreel/doctor.py` | Diagnostics resolve effective synthesis config; wording |
| `vouchreel/app/narration.py` | `approve_narration()` returns content-bound state; `synthesis_settings_sha256` added; docstring |
| `vouchreel/app/api.py` | `POST /api/projects/narration/approve` (from first pass, retained) |
| `frontend/src/screens/NarrationStudio.tsx` | Approval card restructured (status/summary/blockers/action rows); copy corrections; SAPI defaults imported |
| `frontend/src/screens/narrationDraft.ts` | `SAPI5_DEFAULT_RATE_WPM` / `SAPI5_DEFAULT_VOLUME` constants |
| `frontend/src/styles.css` | Approval-card layout styles; sticky-bar clearance for narration studio |
| `frontend/src/types.ts`, `frontend/src/api.ts` | `NarrationApproveResponse` (+ `synthesis_settings_sha256`); `narrationApprove()` client |
| `frontend/src/screens/exportPresentation.ts` + checks | GUI-first approval guidance with CLI fallback (retained from first pass) |
| `tests/test_app_narration.py` | Approval tests incl. settings-change freshness test |
| `tests/test_narration_synthesis.py` | Two coupled-semantics assertions updated; 3 new decoupling/legacy tests |
| `frontend/scripts/narrationDraft.checks.ts` | SAPI5 default assertions |
| `docs/milestones/GUI-06.3.2_APPROVAL_LIFECYCLE_REPORT.md` | This report (rewritten for corrected semantics) |
| `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` | GUI-06 evidence updated |

---

## 7. Tests and Exact Results

New/updated coverage:

| Test | Covers |
|---|---|
| `test_app_narration.py::test_approve_narration_requires_saved_script` | Missing-script rejection |
| `::test_approve_narration_creates_hash_bound_approval` | Successful approval, hashes |
| `::test_approve_narration_with_saved_tts_config` | Snapshot recording |
| `::test_approve_narration_rejects_when_blockers_exist` | Blocker rejection |
| `::test_approve_narration_stale_after_script_edit` | Content staleness + re-approval |
| `::test_approval_remains_valid_after_synthesis_setting_changes` | **WPM, volume, voice changes keep approval; digest changes; text edit still stales** |
| `::test_approve_narration_omitted_segment_not_a_blocker` | Omitted semantics |
| `::test_approve_narration_api_contract` | HTTP contract |
| `test_narration_synthesis.py::test_synthesis_key_changes_with_voice_rate_volume_and_model_settings` | **Audio freshness identity** |
| `::test_project_tts_change_keeps_approval_and_regenerates_stale_audio` | **End-to-end: approval valid + stale audio regenerated with new voice, cache reuse otherwise** |
| `::test_legacy_approvals_remain_valid_under_content_binding_only` | AN-1 + snapshot legacy shapes; tamper ⇒ `invalid` |
| Updated coupled assertions (2 tests) | `check_approval(tts=…)` no longer stales on settings change |
| `narrationDraft.checks.ts` | SAPI5 defaults 200 WPM / 1.0 within backend ranges |

Runs:

```
python -m pytest tests/test_app_narration.py tests/test_narration_synthesis.py \
  tests/test_narration_script.py tests/test_tts_sherpa_config.py tests/test_doctor.py -q
# 182 passed

python -m pytest tests/ -q
# 1037 passed, 6 skipped, 1 failed (pre-existing, see below)

npm run build            # tsc --noEmit && vite build: passed
npm run check:narration-draft / check:export-presentation / check:workflow-draft /
  check:presentation-draft / check:verification-presentation /
  check:layout-utilities / check:dialog-requests   # all passed
```

**Pre-existing unrelated failure:** `tests/test_example.py::test_source_example_contains_only_canonical_files` fails because `examples/narration/script.yaml` (committed in the base commit) and manual-test artifacts (`examples/narration/approval.json`, modified `examples/workflow.yaml`) exist under `examples/`. These are user artifacts outside this slice's changes; they were not modified to make the test pass.

---

## 8. Known Limitations

- Synthesis resolution change means a project with **both** project-level `tts` and a differing legacy approval snapshot now synthesizes with the project settings. This is the intended GUI-06.3.2 semantics; CLI-only projects without project `tts` are unaffected.
- `doctor` diagnostics for sherpa use the resolved config; a project `tts` sherpa config with missing model files surfaces via the existing diagnostic paths.
- Frontend approval UI has no React/WebView2 automated tests (consistent with existing pure-TS check approach); layout fixes are CSS-reviewed, not screenshot-verified here.
- Synthesis, audio import, playback, waveform and timeline remain unimplemented (GUI-06.3.3 / GUI-06.4).

---

## 9. Manual WebView2 Verification Still Required

1. Approval card layout: status explanation, summary, blockers and button no longer collide; sticky save bar does not cover the Readiness card tail.
2. Approve a clean saved script → success alert with hashes; state chip shows Approved.
3. Change WPM/volume/voice in Configuration → approval still shows **Approved** (not stale); only the synthesis digest in a later approval response differs.
4. Edit + save script text → approval shows **Stale** with the backend reason, button re-enabled as fresh approval.
5. Blocked script (needs-review segment) → blockers listed, button disabled with save/resolve hint.
6. Omitted segment with empty text → approvable.
7. SAPI5 rate/volume show 200 WPM / 1.0 defaults with "Provider default" hints; editing, reverting and engine-switching behave as specified.

---

## 10. Stop Instruction

Stop after GUI-06.3.2 for review. Do not proceed to GUI-06.3.3 (Synthesis) until reviewed.
