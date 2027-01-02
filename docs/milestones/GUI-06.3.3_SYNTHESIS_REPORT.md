# Vouchreel GUI-06.3.3 — Narration Synthesis, Studio Consolidation & Export Navigation Report

**Status:** Implemented — awaiting manual WebView2 review  
**Milestone:** GUI-06.3.3 (Narration synthesis, studio consolidation, export navigation)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** GUI-triggered narration synthesis, tracked job lifecycle, grounded per-segment audio read model and freshness, consolidation of Narration Studio into three primary sections, functional Proceed to Export navigation, and omitted-segment export preflight handling. Audio import, playback, waveform and timeline editing remain out of scope (GUI-06.4).

---

## 1. Reconnaissance (reconfirmed contracts)

| Contract | Location | Notes |
|---|---|---|
| `synthesize_project(project_path)` | `vouchreel/narration.py` | Atomic orchestration: validates approval (`check_approval` must be `approved`), blockers, resolves synthesis TTS via `resolve_synthesis_tts`, reuses cache via `_cache_hit`, stages per-segment audio, commits manifest + project YAML atomically, rolls back on failure. Reused unchanged by the GUI service. |
| `resolve_synthesis_tts(project, approval, project_dir)` | `vouchreel/narration_script.py` | Current saved project `tts` wins; legacy approval snapshot is fallback (GUI-06.3.2 decoupling). |
| `synthesis_key_for(text, tts)` | `vouchreel/narration.py` | Audio freshness identity: segment text + full synthesis configuration digest. |
| `SynthesizeResult` | `vouchreel/narration.py` | `manifest`, counts (`generated`, `uploaded`, `reused_cache`, `omitted`), engine, voice, approval SHA, per-segment payloads, `to_dict()`. |
| Audio manifest `narration/audio.json` | `vouchreel/narration.py` | `AudioEntry` per segment: path, hash, duration, source, status, engine/voice/options/settings digest/text digest/synthesis key, codec/rate/channels. |
| `JobManager` | `vouchreel/app/jobs.py` | In-memory thread-safe job registry (`pending`, `running`, `succeeded`, `failed`, `cancelled`); services spawn worker threads, as with VerificationService. |
| CLI `narration synthesize` | `vouchreel/cli.py` | Calls `synthesize_project`; `--json` prints `result.to_dict()`. Unchanged. |
| Render preflight / render integration | `vouchreel/narration_alignment.py`, `vouchreel/app/rendering.py` | Validates approval + manifest + audio integrity before capture. |
| Frontend narration API/read models | `frontend/src/api.ts`, `frontend/src/types.ts`, `frontend/src/screens/NarrationStudio.tsx` | Script review, approval state, TTS config. No synthesis/audio read model existed before this milestone. |

**Gaps found and addressed:**
1. Missing GUI-triggered synthesis job/API, per-segment audio read model, and synthesis UI.
2. Omitted segments failed synthesis with empty text and required a manifest entry in export preflight; all-omitted projects also required an audio manifest. Omitted segments are now excluded from synthesis and require no audio or manifest in preflight/planning.
3. Synthesis status polling could read `workflow.yaml` concurrently with the worker's atomic commit on Windows (open read handle caused `os.replace` access denied). Status polling now returns the last authoritative pre-synthesis audio snapshot while a job is active and recomputes from disk after terminal state.
4. Narration Studio had five/six separate card regions with a non-functional Proceed to Export action. Consolidated into exactly three primary sections with a functional export navigation.

---

## 2. Backend

### 2.1 Application service (`vouchreel/app/narration.py`, `NarrationService`)

- `audio_state()` → grounded per-segment audio read model.
- `synthesis_status()` → `{job, result, audio}`: latest project-scoped synthesis job, authoritative result payload, and audio read model. While a job is active, returns the cached pre-run audio snapshot without re-reading the project file concurrently with the worker commit.
- `start_synthesis()` → preflight gates mirroring engine validation (approved, no blockers, synthesis configuration resolvable, engine available), refuses concurrent jobs (`narration_synthesis_already_running`), creates a non-cancellable `JobManager` job (`kind = "narration_synthesis"`) and runs `synthesize_project()` on a daemon worker thread. No parallel synthesis implementation.
- `_execute_synthesis()` → `jobs.start` → engine runner → `succeed` with real counts or `fail` with a safe scrubbed message. No fabricated progress percentages.
- Injectable `synthesis_runner` for tests; `Application` accepts `narration_synthesis_runner`.

**Preflight errors (before any job is created):**
- `409 narration_not_approved` — approval missing or stale/invalid (reason included).
- `400 narration_synthesis_blocked` — review blockers present (`details.blockers`).
- `400 narration_synthesis_not_ready` — no engine configured / engine unavailable (`details.readyReasons`).
- `409 narration_synthesis_already_running` — active synthesis exists.

**Job outcome semantics:** `synthesize_project` is atomic — any segment failure rolls back all staged audio/manifest/YAML, so the job ends `failed` (never partial success) and previous committed audio remains intact. A job reports `succeeded` only after every required segment succeeds; counts come from `SynthesizeResult.to_dict()`. No cancellation control is exposed because the engine has no cooperative cancel hook.

### 2.2 API routes (`vouchreel/app/api.py`)

| Route | Method | Handler | Response |
|---|---|---|---|
| `/api/projects/narration/synthesis` | GET | `synthesis_status()` | `{job: JobSummary|null, result: {...}|null, audio: NarrationAudioState}` |
| `/api/projects/narration/synthesize` | POST (no payload) | `start_synthesis()` | `{job: JobSummary}` (then poll GET) |

Errors use the standard `AppError` shape with the codes above. Existing narration script/config/approval routes are unchanged.

### 2.3 Job lifecycle states exposed

`pending` → `running` → `succeeded` / `failed` (JobSummary). The frontend polls only while a job is `pending`/`running`. No percentage progress is shown.

### 2.4 Per-segment audio read model (`audio_state()` → `audio`)

```
{
  scriptAvailable, approval: {state, reasons}, blockers,
  tts: TtsConfig|null, settingsSha256,
  engineAvailable, engineDiagnostic, canSynthesize, readyReasons,
  manifestError, segments: [{
    id, step, disposition, omissionReason, uploadedAudio,
    available, freshness: "current"|"stale"|"missing"|"omitted",
    source, audio, durationSeconds, codec, sampleRate, channels,
    engine, voice, settingsSha256, error
  }]
}
```

Freshness rules (grounded): omitted segments are `omitted`; segments without a manifest entry are `missing` (segments whose only reference is `uploaded_audio` are `stale`, because the upload has not been materialized by a synthesis run); manifest entries whose audio file is missing or hash-changed are `stale` with an explanation; `uploaded` entries are `current` when the audio file matches the manifest; generated entries are `current` only when `entry.synthesis_key` equals the current synthesis key for the segment text and configuration, `entry.text_sha256` is recorded, and `entry.settings_sha256` equals the current settings digest; otherwise `stale` with an explanation; generated entries are `stale` when no synthesis configuration is recorded. No fabricated duration, file size, waveform or playback state; all metadata is read from the engine manifest.

### 2.5 Omitted segments and export preflight/planning (`vouchreel/narration.py`, `vouchreel/narration_alignment.py`)

- `synthesize_project()`: omitted segments are skipped (no text/upload requirement, no synthesis, no manifest entry, no `Action.narration` path is bound for their step, excluded from result segments); `SynthesizeResult.omitted` and `to_dict()["counts"]["omitted"]` added additively.
- `preflight_managed_narration()`: skips manifest-entry checks for omitted segments and accepts an all-omitted approved script without any audio manifest (missing audio is not treated as an export blocker when narration is legitimately not required).
- `build_managed_plan()`: emits an explicit `omitted` plan record for omitted segments without timing/audio errors, and does not require a manifest for an all-omitted script.
- `audio_plan_from_managed_plan()` ignores non-fitting statuses, so omitted segments produce no audio cue.

---

## 3. Audio freshness semantics (preserved GUI-06.3.2 separation)

| Change | Approval | Existing audio |
|---|---|---|
| Narration text edited | Stale | Stale |
| Workflow/script mapping changed | Stale | Stale |
| WPM changed | Valid | Stale |
| Volume changed | Valid | Stale |
| Voice changed | Valid | Stale |
| Model/speaker changed | Valid | Stale |
| No relevant changes | Valid | Current (cache reused) |

Regeneration resolves the current saved configuration via `resolve_synthesis_tts()`. Old audio files are preserved on disk; stale clips are never reused or presented as current. Legacy approval compatibility and integrity protections are unchanged.

---

## 4. Frontend — consolidated Narration Studio

### 4.1 Three primary sections (in order)

1. **Overview & Readiness** — directly below the Narration Studio heading.
   - Displays real project counts: `N workflow steps`, `N script segments`, `N ready to approve`, `N omitted`, plus needs-review/mapping indicators when present.
   - Three visually distinct status groups with paired label/status/detail and sufficient spacing (responsive grid that stacks naturally): **Configuration**, **Approval**, **Audio**.
   - Audio group shows availability and freshness honestly (e.g. `0 audio files available`, `N audio files available · all current`, stale/missing counts) and never labels script segments as attached audio.
   - One next recommended action derived from actual state: **Edit narration** → **Configure narration engine** → **Approve narration** → **Review and re-approve** → **Synthesize audio** → **Proceed to Export**. Edit/configure scroll to the relevant section; approve/synthesize invoke the existing backend-backed actions; export uses the existing workspace navigation. Actions that are unavailable are not offered; unsaved script/config disables the relevant actions with an explanation. All-omitted projects treat configuration/audio as `Not required` and proceed to Export.
   - Export hint comes from authoritative render preflight (`GET /api/projects/render/preflight`): ready checks pass → export ready; blocked → concise blocking explanation directing the user to Export Workspace guidance. The action navigates to Export Workspace only; it never renders automatically.

2. **Narration Script & Approval** — script editing remains the primary activity.
   - Preserves GUI-06.2 draft, per-segment editing, Save/Revert, required/omitted semantics, stale-write protection and backend review findings.
   - Review summary/findings are followed by a single integrated approval block (status banner, blockers/omitted information, Approve/Re-approve action and hint). The separate large Approval card is removed; approval backend lifecycle is unchanged.
   - Presentation remains backend-authoritative with the corrected GUI-06.3.2 states (approved/stale/invalid/not approved/blocked) and no raw hashes in the user-facing view.

3. **Narration Configuration & Synthesis** — one section with logically distinct panes.
   - **Configuration** preserves GUI-06.3.1: SAPI5, Sherpa/Kokoro, Provider advanced configuration, voice, WPM, volume, model directory, speaker ID, lexicon, validation/diagnostics, Save/Revert, SAPI5 defaults (200 WPM, volume 1.0). Save configuration persists settings.
   - **Synthesis** shows current engine, configuration readiness (including unsaved state), approval readiness, counts, actual job state banner (queued/running/complete/failed/cancelled), Synthesize audio / Regenerate audio action, actionable errors/readiness reasons and the per-segment list (freshness chip, source, real duration, error). No playback or waveform controls.
   - Synthesis is disabled when configuration has unsaved changes, with an explicit hint to save configuration first; synthesis always uses the saved settings. Configuration changes do not stale approval but make existing audio stale.
   - Save configuration and Synthesize audio are separate actions.

### 4.2 Proceed to Export navigation

- `Workspace` passes its existing `onNavigate` callback into `NarrationStudio`; `openExportSection()` calls `onNavigate?.("export")`, reusing the existing state-driven workspace navigation (no URL routing or parallel navigation).
- Active project and workspace state are preserved; navigation is guarded by the existing unsaved-change guard.
- No render or other operation is triggered automatically.
- Existing rendered video availability in Export Workspace remains independent of current narration approval/synthesis state.

### 4.3 Export guidance (`frontend/src/screens/exportPresentation.ts`)

- Missing manifest → point to **Synthesize narration in Narration Studio** (CLI fallback retained).
- Missing/changed audio files → re-synthesis in Narration Studio (CLI fallback retained).
- Approval states → GUI approval in Narration Studio.
- Timing/overflow and mapping remain CLI-only.
- Previously rendered videos remain accessible even when a new render is blocked.

---

## 5. Files changed

| File | Change |
|---|---|
| `vouchreel/narration.py` | Omitted-segment synthesis skip; `omitted` count/`SynthesizeResult` field |
| `vouchreel/narration_alignment.py` | Omitted-segment manifest/timing exemptions; all-omitted preflight/plan; `STATUS_OMITTED` |
| `vouchreel/app/narration.py` | `audio_state()`, `synthesis_status()`, `start_synthesis()`, `_execute_synthesis()`; cached active audio snapshot to avoid commit/read race; job wiring |
| `vouchreel/app/api.py` | `GET /api/projects/narration/synthesis`, `POST /api/projects/narration/synthesize` |
| `vouchreel/app/runtime.py` | `NarrationService(projects, jobs, synthesis_runner=...)`; `narration_synthesis_runner` injection |
| `frontend/src/types.ts` | Audio read model, synthesis status, counts, job summary types |
| `frontend/src/api.ts` | `narrationSynthesis()`, `narrationSynthesize()` |
| `frontend/src/screens/narrationApprovalPresentation.ts` | Approval presentation (retained), synthesis freshness/action/job helpers, TTS engine label, new Overview & Readiness calculation and next-action selection |
| `frontend/src/screens/NarrationStudio.tsx` | Three-section consolidation; overview status groups/next action; integrated approval in Script section; Configuration & Synthesis panes with save-first synthesis gating; job banner; per-segment audio list; Proceed to Export navigation via `onNavigate`; authoritative preflight hint |
| `frontend/src/screens/Workspace.tsx` | Passes existing `onNavigate` into Narration Studio; removes stale narrated-step context prop |
| `frontend/src/styles.css` | Three-section/readiness-group/config-synthesis layout, spacing, wrapping and narrow-window stacking styles |
| `frontend/src/screens/exportPresentation.ts` | Synthesis-aware blocker guidance; CLI fallback retained |
| `frontend/scripts/narrationApprovalPresentation.checks.ts` | Approval, synthesis, job, overview, next-action and navigation-callback checks |
| `frontend/scripts/check-narration-approval-presentation.mjs` | Source-structure guards for three-section order, no removed card layout, unsaved-config gating, real navigation wiring |
| `frontend/scripts/exportPresentation.checks.ts` | Updated blocker-guidance assertions |
| `tests/test_app_narration.py` | Synthesis service/API tests incl. invalid/unavailable engine, job lifecycle/repeat guard, script-edit audio staleness, failure preservation |
| `tests/test_narration_synthesis.py` | Omitted segments, all-omitted no-TTS incl. preflight without manifest, counts assertions |
| `docs/milestones/GUI-06.3.3_SYNTHESIS_REPORT.md` | This report |
| `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` | GUI-06 snapshot and QA evidence updated honestly |

_Note:_ `examples/workflow.yaml` and the untracked `examples/narration/` files were already present as manual-test artifacts before this session and were not modified to force test results.

---

## 6. Tests and exact results

### Focused backend (run)
```
python -m pytest tests/test_app_narration.py tests/test_narration_synthesis.py \
  tests/test_narration_script.py tests/test_narration.py \
  tests/test_narration_alignment.py tests/test_doctor.py tests/test_app_render.py -q
# 271 passed
```

Coverage includes: synthesis without approval; stale/invalid approval; missing engine configuration; unavailable engine dependency; valid synthesis; current audio reuse; regeneration after configuration changes; script edits staling approval + audio; engine execution failure; failure preserving existing audio; omitted segments excluded; all-omitted preflight without manifest; job lifecycle pending/running/succeeded and concurrent-request guard; per-segment audio read model; API contract.

### Full Python suite (run)
```
python -m pytest tests/ -q
# 1051 passed, 6 skipped, 2 failed
```
The 2 failures are unrelated pre-existing manual-artifact failures:
- `tests/test_audio.py::test_existing_yaml_loads_with_audio_defaults` — expects `examples/workflow.yaml` steps to have no narration, but the pre-existing manual artifact contains narration paths.
- `tests/test_example.py::test_source_example_contains_only_canonical_files` — extra pre-existing `examples/narration/` artifacts (script/approval/audio/steps).

No unrelated user artifacts were altered to force a green suite.

### Frontend (run)
```
cd frontend
npm run build
# tsc --noEmit && vite build: passed

npm run check:workflow-draft
npm run check:presentation-draft
npm run check:narration-draft
npm run check:narration-approval-presentation
npm run check:verification-presentation
npm run check:export-presentation
npm run check:layout-utilities
npm run check:dialog-requests
# all passed
```

New/updated frontend checks cover: three-section source order; Overview counts and three status groups; next-action selection for every state (edit/configure/approve/re-approve/synthesize/export); unsaved script/configuration gating; synthesis job state presentation; freshness/current/stale/missing/omitted indicators; all-omitted not requiring audio; Proceed to Export callback invocation and Workspace `onNavigate` wiring; existing approval-presentation and export-guidance regressions.

---

## 7. Known limitations

- Synthesis is non-cancellable (engine has no cooperative cancel hook) — no cancel control exposed.
- No partial-success job state: engine commits atomically; a segment failure rolls back and reports `failed`, preserving previous audio.
- Job registry is in-memory; closing the app during a run loses tracking (staging is cleaned by the engine).
- Export preflight validates approval/manifest/hash/duration integrity; configuration-change synthesis-key staleness is reported in the Narration Studio read model and next-action state but is not independently recomputed by render preflight.
- No audio import, playback, waveform or timeline editing (GUI-06.4).
- Frontend checks exercise pure TypeScript presentation logic and source wiring guards; React interaction and WebView2 behavior remain manual.

---

## 8. Manual WebView2 verification still required

1. Narration Studio shows exactly three primary sections in order: Overview & Readiness, Narration Script & Approval, Narration Configuration & Synthesis; no separate large Approval card remains.
2. Overview shows real workflow/script/ready-to-approve/omitted counts and clearly separated Configuration/Approval/Audio groups; long text and narrow windows wrap/stack without overflow; sticky save bar does not cover final content.
3. Next action changes appropriately: missing script → Edit narration (focuses Script); not approved → Approve narration; stale → Review and re-approve; approved with missing/stale audio → Synthesize audio; required audio current → Proceed to Export; all-omitted approved project → Proceed to Export without requiring an engine/audio.
4. Approve/re-approve inside Narration Script & Approval still works with blockers/unsaved protection and corrected green/amber/red/neutral presentation.
5. Configuration Save and Synthesize audio are distinct; editing configuration without saving disables synthesis with the save-first hint; saving refreshes freshness (approval stays valid, audio becomes stale).
6. Synthesize triggers real job transitions pending → running → succeeded/failed with per-segment Current/Stale/Missing/Omitted updates; Regenerate audio appears when audio exists; failure shows a safe message and preserves previous audio.
7. Clicking **Proceed to Export** navigates to Export Workspace for the active project without starting a render; a blocked export shows the concise preflight explanation/hint directing to Export Workspace guidance; previously rendered video remains accessible.
8. Export Workspace guidance for missing/changed audio points to Narration Studio synthesis; timing/mapping remain CLI guidance; no audio playback/waveform/timeline controls are exposed.
9. Confirm SAPI5 defaults remain 200 WPM / volume 1.0 and existing GUI workflows/sections regressions are intact.

---

## 9. Stop instruction

Stop after GUI-06.3.3 for manual review before GUI-06.4.
