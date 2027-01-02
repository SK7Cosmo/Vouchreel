# Vouchreel GUI-06.3 — Narration Configuration & Synthesis Reconnaissance

**Status:** Reconnaissance only — no implementation  
**Milestone:** GUI-06.3 (Narration configuration, approval, synthesis)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** Investigate existing contracts, identify gaps, propose changes for GUI-06.3.

---

## 1. Executive Summary

GUI-06.1 and GUI-06.2 implemented Narration Studio script drafting, editing, review-state resolution and read-only approval reporting. GUI-06.2.5 added Export Workspace readiness integration with CLI-accurate blocker guidance.

GUI-06.3 must add the missing narration lifecycle stages that users can perform entirely through the GUI:

1. **Engine configuration** — select SAPI5 (default) or Kokoro/sherpa-onnx (optional), configure voice/model/speaker/lexicon, see diagnostics.
2. **Approval lifecycle** — approve/re-approve the script with hash-bound TTS configuration, view blockers.
3. **Synthesis** — GUI-triggered synthesis job with progress/completion/error states, per-segment audio availability.
4. **Export integration** — update GUI-06.2.5 blocker guidance where genuine GUI actions now exist.

No backend capabilities may be invented; all GUI features must map to existing engine/CLI contracts.

---

## 2. Existing Reusable Contracts

### 2.1 CLI narration commands (`vouchreel/cli.py`)

| Command | Function | Arguments | Purpose |
|---|---|---|---|
| `narration draft` | `narration_draft()` (line 631) | `project`, `--events`, `--from-script`, `--force` | Creates `narration/script.yaml` from evidence or user script |
| `narration review` | `narration_review()` (line 689) | `project`, `--json` | Displays segment text, mapping, provenance, status, approval state |
| `narration approve` | `narration_approve()` (line 884) | `project`, `--engine`, `--provider`, `--voice`, `--model-dir`, `--speaker-id`, `--lexicon`, `--option` | Validates script, writes hash-bound `approval.json` |
| `narration synthesize` | `narration_synthesize()` (line 1049) | `project`, `--json` | Synthesizes approved segments, materializes uploaded audio |
| `narration import-audio` | `narration_import_audio()` (line 1000) | `project`, `--step`, `--file`, `--text`, `--json` | Copies user audio into project, binds to script step |
| `narration preview` | `narration_preview()` (line 1092) | `project`, `--capture-provider`, `--no-audio`, `--json` | Plans narration timing, optional audio preview |

### 2.2 Engine configuration model (`vouchreel/narration_script.py`)

`TtsConfig` (line 220) — strict pydantic model with `settings_sha256` digest:

| Field | SAPI | Sherpa | Provider |
|---|---|---|---|
| `engine` | `"sapi"` | `"sherpa"` | `"provider"` |
| `provider_spec` | forbidden | forbidden | required |
| `voice` | required | forbidden | optional |
| `model_dir` | forbidden | required | forbidden |
| `speaker_id` | forbidden | required | forbidden |
| `lexicon` | forbidden | required | forbidden |
| `options` | rate/volume only | forbidden | optional |
| `settings_sha256` | auto-computed | auto-computed | auto-computed |

`create_tts_config()` (line 341) — builds validated `TtsConfig` with settings digest. Validates engine-specific constraints through `validate_sapi_options()` / `validate_sherpa_settings()`.

### 2.3 SAPI5 implementation (`vouchreel/tts.py`)

| Item | Contract |
|---|---|
| `list_sapi_voices()` (line 145) | Enumerates installed SAPI5 voices via pyttsx3. Returns `list[SapiVoice]` with `id`, `name`, `languages`, `gender`. Windows only. |
| `SapiTtsProvider` (line 178) | `synthesize(text, directory) -> Path`. Matches approved voice by exact id/name (no fallback). Applies `rate` (0-500) and `volume` (0-1). Validates output with FFmpeg probe. |
| `validate_sapi_options()` (line 35) | Validates `rate` (int 0-500) and `volume` (number 0-1). Rejects unknown options. |
| `SAPI_INSTALL_HINT` (line 24) | `'Install optional Windows SAPI5 TTS with python -m pip install "vouchreel[tts-sapi]" (pyttsx3>=2.99,<3).'` |
| `SapiTtsError` | Raised on platform/dependency/voice/configuration failure. No silent fallback. |

### 2.4 Kokoro/sherpa-onnx implementation (`vouchreel/tts_sherpa.py`)

| Item | Contract |
|---|---|
| `validate_sherpa_settings()` (line 52) | Validates `model_dir` (non-empty), `speaker_id` (non-negative int), `lexicon` (non-empty list). Structural only, no filesystem access. |
| `resolve_sherpa_paths()` (line 134) | Resolves model directory (project-relative or absolute), validates ONNX model file (`model.int8.onnx` or `model.onnx`), `voices.bin`, `tokens.txt`, lexicon files. Read-only probe. |
| `SherpaKokoroTtsProvider` (line 259) | `synthesize(text, directory) -> Path`. Lazily imports `sherpa_onnx`. Validates speaker ID against `num_speakers`. Writes validated WAV. |
| `SHERPA_INSTALL_HINT` (line 28) | `'Install optional local Kokoro TTS with python -m pip install "vouchreel[tts-sherpa]" (sherpa-onnx>=2.0.4,<3). Model files are user-supplied separately and are never downloaded automatically.'` |
| `SherpaTtsError` | Raised on configuration/runtime failure. No fallback engine. |

### 2.5 Kokoro model requirements

Inside `model_dir`:
- `model.int8.onnx` or `model.onnx` (exactly one)
- `voices.bin` (readable, non-empty)
- `tokens.txt` (readable, non-empty)
- Lexicon files (readable, non-empty; relative paths resolve inside `model_dir`, absolute paths allowed)

Documentation: `docs/guides/KOKORO_SETUP.md`

### 2.6 Doctor/diagnostic functionality (`vouchreel/doctor.py`)

| Function | Purpose |
|---|---|
| `tts_diagnostics(project_path)` (line 681) | Reports SAPI5 or sherpa readiness. Never emits `FAIL`. Reads approval.tts to determine configured engine. |
| `_sherpa_tts_diagnostics()` (line 473) | Detailed sherpa diagnostics: dependency availability, model directory, model files, lexicon, speaker ID. |
| `run_checks(project)` (line 836) | FFmpeg, browser, font, TTS diagnostics combined. |

### 2.7 Synthesis orchestration (`vouchreel/narration.py`)

| Item | Contract |
|---|---|
| `synthesize_project(project_path)` (line 847) | Validates approval state (`approved` required), checks `approval_blockers`, loads `approval.tts`, synthesizes generated segments, reuses cache when synthesis key/settings/hash match, atomic commit of manifest + project YAML. Raises `NarrationError` on any failure. |
| `SynthesizeResult` (line 500) | `manifest`, `generated`, `uploaded`, `reused_cache`, `engine`, `voice`, `approval_sha256`, `segments[]`. |

### 2.8 Approval invalidation rules (`vouchreel/narration_script.py`)

`check_approval()` (line 1074) — states: `approved`, `not_approved`, `stale`, `invalid`:

| Check | Failure result |
|---|---|
| No `approval.json` file | `not_approved`, reason: "approval file does not exist" |
| Approval digest mismatch | `invalid`, reason: "approval digest does not match approval contents" |
| Workflow identity changed | `stale`, reason: "workflow identity has changed since approval" |
| Script speech content/mapping changed | `stale`, reason: "script speech content or mapping has changed since approval" |
| TTS settings changed (when tts supplied) | `stale`, reason: "approved TTS settings have changed" |
| All checks pass | `approved`, reasons: [] |

`approve_script()` (line 1034) — validates `approval_blockers`, writes hash-bound `approval.json` with optional `tts`.

### 2.9 Existing frontend Narration Studio (`frontend/src/screens/NarrationStudio.tsx`)

Current state (GUI-06.2):
- Script workspace: segment list, editor, draft/save/revert
- Readiness panel (read-only): Script, Review, Approval, Audio rows
- Approval: shown verbatim from `check_approval`, no approval action, note says "No approval action exists here"
- Audio row: "Audio generation, import and playback are not connected to this workspace yet" / "Not reported"
- Review section: mapping errors, blockers, "Review draft" button
- EditorActionBar: Save/Revert with dirty tracking
- No engine configuration, no synthesis, no voice selection

### 2.10 Existing API routes (`vouchreel/app/api.py`, `frontend/src/api.ts`)

| Route | Method | Handler | Frontend client |
|---|---|---|---|
| `/api/projects/narration` | GET | `app.narration.current()` | `api.narration()` |
| `/api/projects/narration/draft` | POST | `app.narration.draft()` | `api.narrationDraft()` |
| `/api/projects/narration/preview` | POST | `app.narration.preview()` | `api.narrationPreview()` |
| `/api/projects/narration/save` | POST | `app.narration.save()` | `api.narrationSave()` |

No routes exist for: TTS config, approval creation, synthesis, audio import.

### 2.11 Application service (`vouchreel/app/narration.py`)

`NarrationService` (line 157) — thin adapter over `narration_script`:
- `current()` — returns saved script + review
- `draft()` — drafts candidate without writing
- `preview()` — validates/reviews candidate without writing
- `save()` — atomic save with stale-write protection (`scriptSha256` token)

Deliberately out of scope: approval creation, synthesis, voice/TTS configuration, audio import.

### 2.12 Job model (`vouchreel/app/jobs.py`)

`JobManager` — in-memory, thread-safe job registry:
- `create(kind, title, cancellable=True)`, `get()`, `list()`, `start()`, `progress()`, `succeed()`, `fail()`, `request_cancel()`, `cancel()`
- `JobState`: PENDING, RUNNING, SUCCEEDED, FAILED, CANCELLED
- `TERMINAL_STATES`: SUCCEEDED, FAILED, CANCELLED
- No worker implementations exist yet (GUI-1 introduces model only)

### 2.13 Frontend types (`frontend/src/types.ts`)

| Type | Fields |
|---|---|
| `NarrationSegment` | id, step, text, status, review_reasons, overflow, provenance, uploaded_audio, disposition, omission_reason, review_state, review_issues |
| `NarrationScriptPayload` | schema_version, generator, segments[] |
| `NarrationApprovalState` | state ("approved"\|"not_approved"\|"stale"\|"invalid"), reasons[] |
| `NarrationReview` | project, script, schema_version, generator, approval, mapping_valid, validation_errors, blockers, summary, segments[] |
| `NarrationScriptState` | available, scriptPath, scriptSha256, script, review |
| `JobSummary` | id, kind, title, state, progress, message, error |

No types exist for: TtsConfig, synthesis job, audio segment status.

---

## 3. Missing Application/API Capabilities

### 3.1 TTS/Engine configuration
**Missing:** No application service, API route, or frontend UI for selecting/validating engine configuration (SAPI voice, sherpa model/speaker/lexicon).

**Available backend:** `create_tts_config()`, `validate_sapi_options()`, `validate_sherpa_settings()`, `list_sapi_voices()`, `resolve_sherpa_paths()` — all pure, importable functions.

### 3.2 Approval creation
**Missing:** No application service, API route, or frontend UI for approving the script with TTS configuration.

**Available backend:** `approve_script(project, tts=)`, `check_approval()`, `approval_blockers()`.

### 3.3 Synthesis
**Missing:** No application service, API route, job orchestration, or frontend UI for GUI-triggered synthesis.

**Available backend:** `synthesize_project(project_path)` — validates approval, synthesizes segments, returns `SynthesizeResult`. Raises `NarrationError` on failure.

### 3.4 Audio import
**Missing:** No application service, API route, or frontend UI for importing audio files.

**Available backend:** `import_audio(project, step, file, text)` — out of scope for GUI-06.3 (deferred to GUI-06.4 per task).

### 3.5 Artifact read model for generated audio
**Missing:** No typed artifact endpoint or read model for `narration/step-XX/*.wav` files produced by synthesis.

**Available:** Files are written to disk by `synthesize_project`; no GUI serving layer exists yet.

---

## 4. Proposed Frontend/Backend Changes

### Slice 1 — Engine configuration service + API

**Backend (`vouchreel/app/narration.py` — additive):**
- Add `NarrationService` methods (or new service class):
  - `tts_config_candidates()` — returns available engines (`sapi`, `sherpa`, `provider`) with platform/dependency availability
  - `list_sapi_voices()` — returns enumerated voices (Windows only, graceful degradation off-Windows)
  - `validate_sherpa_config(model_dir, speaker_id, lexicon, project_dir)` — validates sherpa settings + resolves paths, returns `ResolvedSherpaPaths`-equivalent
  - `save_tts_config(tts_config)` — validates and stores TTS config (as part of approval flow, not standalone)

**API (`vouchreel/app/api.py`):**
- `GET /api/projects/narration/engines` — available engines with availability diagnostics
- `GET /api/projects/narration/voices` — SAPI5 voice list (Windows only)
- `POST /api/projects/narration/tts-config` — validate and store TTS configuration (validation only, no write until approval)

**Frontend (`frontend/src/`):**
- New `narration.ts` API client functions for engines, voices, tts-config
- New types: `TtsConfig`, `EngineInfo`, `SapiVoice`, `SherpaConfig`
- Narration Studio: Configuration section replaces "Reserved" placeholder with engine selector, voice/model/speaker/lexicon fields, diagnostics

### Slice 2 — Approval lifecycle service + API

**Backend:**
- `approve_narration(tts_config)` — calls `approve_script()` with validated `TtsConfig`, returns approval state
- Reuse existing `current()` for approval state reporting

**API:**
- `POST /api/projects/narration/approve` — body: `{ tts: TtsConfig }`, returns approval state

**Frontend:**
- Approval section in Narration Studio: "Approve" button (disabled when blockers exist), blocker list, approval state chip, re-approve when stale/invalid
- Approval invalidation: editing script or changing TTS config shows stale state

### Slice 3 — Synthesis service + API + job

**Backend:**
- `synthesize_narration()` — creates job, runs `synthesize_project()` in worker thread, reports progress/completion/failure
- Job kind: `"narration_synthesis"` (or reuse `"narration"`)
- Progress reporting per segment (optional, based on actual backend events)

**API:**
- `POST /api/projects/narration/synthesize` — starts synthesis job, returns `JobSummary`
- `GET /api/projects/narration/synthesize` (or reuse job endpoint) — poll synthesis status

**Frontend:**
- Synthesis section: "Synthesize" button (disabled when not approved), progress indicator, per-segment audio status, completion/error states

### Slice 4 — Export integration (GUI-06.2.5 update)

**Frontend (`exportPresentation.ts`):**
- Update `narrationBlockerExplanation()` where GUI actions now exist:
  - `not_approved` → mention GUI approval (if slice 2 implemented)
  - Missing audio manifest → mention GUI synthesis (if slice 3 implemented)
- Keep CLI guidance for operations still not in GUI (audio import, etc.)

---

## 5. Required Lifecycle Transitions

```
Draft script → Save → (text valid → Ready) / (text empty → Needs review)
                                              ↓
                              Configure TTS engine (SAPI voice / sherpa model+speaker+lexicon)
                                              ↓
                              Approve script (hash-bound, TTS config recorded)
                                              ↓
                              Synthesis (per-segment audio generated)
                                              ↓
                              Render (new render blocked until narration ready)
```

Invalidation rules:
- Editing script text → approval becomes `stale` ("script speech content or mapping has changed since approval")
- Changing workflow identity → approval becomes `stale` ("workflow identity has changed since approval")
- Changing TTS config → approval becomes `stale` ("approved TTS settings have changed")
- No approval → `not_approved` ("approval file does not exist")
- Corrupted approval → `invalid`

Omitted segments:
- `disposition: "omitted"` — excluded from synthesis, no narration required, not an approval blocker
- Restoring to `required` with empty text → `needs_review`
- Restoring to `required` with valid text → `ready` on save

---

## 6. Error and Diagnostic Handling

### 6.1 Backend errors (existing, reuse as-is)

| Error type | Raised by | Meaning |
|---|---|---|
| `NarrationScriptError` | `approve_script()`, `check_approval()` | Script/approval validation failure |
| `NarrationError` | `synthesize_project()` | Synthesis failure (approval not approved, TTS missing, segment failure) |
| `SapiTtsError` | `SapiTtsProvider`, `list_sapi_voices()` | SAPI5 platform/dependency/voice failure |
| `SherpaTtsError` | `SherpaKokoroTtsProvider`, `resolve_sherpa_paths()` | Sherpa configuration/model/lexicon failure |
| `ValidationError` (pydantic) | `create_tts_config()` | Invalid TtsConfig fields |
| `ConflictError` | `NarrationService.save()` | Stale script token |

### 6.2 Frontend error handling patterns

Follow existing `NarrationStudio.tsx` patterns:
- `operationError` state with `Alert` component
- `backendIssues` for segment-level validation
- `staleDocument` for concurrency conflicts
- `classifyNarrationError()` for ApiError details mapping

### 6.3 Diagnostics to surface

| Diagnostic | Source | GUI presentation |
|---|---|---|
| SAPI5 not on Windows | `list_sapi_voices()` / `_load_pyttsx3()` | "SAPI5 TTS is only supported on Windows" |
| pyttsx3 not installed | `list_sapi_voices()` | Install hint: `vouchreel[tts-sapi]` |
| No SAPI5 voices | `list_sapi_voices()` returns [] | "No SAPI5 voices are installed" |
| Sherpa dependency missing | `resolve_sherpa_paths()` / `_load_sherpa()` | Install hint: `vouchreel[tts-sherpa]` |
| Model directory missing | `resolve_sherpa_paths()` | "Kokoro model directory not found" |
| Missing ONNX model / voices.bin / tokens.txt | `resolve_sherpa_paths()` | Specific missing file |
| Speaker ID out of range | `SherpaKokoroTtsProvider._validate_speaker_id()` | Valid range 0..N-1 |
| Synthesis failure | `synthesize_project()` / provider.synthesize() | Per-segment error, no silent fallback |

---

## 7. Proposed Implementation Slices

### Slice 1: Engine configuration
**Files:**
- `vouchreel/app/narration.py` — add TTS config/engine/voice query methods
- `vouchreel/app/api.py` — add `/api/projects/narration/engines`, `/api/projects/narration/voices`, `/api/projects/narration/tts-config`
- `frontend/src/api.ts` — add typed clients
- `frontend/src/types.ts` — add `TtsConfig`, `EngineInfo`, `SapiVoice`, `SherpaConfig` types
- `frontend/src/screens/NarrationStudio.tsx` — Configuration section (engine selector, voice/model/speaker/lexicon fields, diagnostics)
- `frontend/src/icons.tsx` — no new icons needed (existing: `settings`, `mic`, `lock`, `alert`, `check`)

**Tests:**
- `tests/test_app_narration.py` — add TTS config/engine/voice API tests
- `tests/test_tts_sapi_smoke.py` — already exists (Windows only)
- `tests/test_tts_sherpa_config.py` — already exists

### Slice 2: Approval lifecycle
**Files:**
- `vouchreel/app/narration.py` — add `approve_narration()` method
- `vouchreel/app/api.py` — add `/api/projects/narration/approve`
- `frontend/src/api.ts` — add `narrationApprove()` client
- `frontend/src/screens/NarrationStudio.tsx` — Approval section (approve button, blocker list, state chip)

**Tests:**
- `tests/test_app_narration.py` — add approval API tests
- Existing `tests/test_narration_script.py` — already covers `approve_script()`

### Slice 3: Synthesis
**Files:**
- `vouchreel/app/narration.py` — add `synthesize_narration()` with job orchestration
- `vouchreel/app/runtime.py` — register any new service if needed
- `vouchreel/app/api.py` — add `/api/projects/narration/synthesize`
- `frontend/src/api.ts` — add `narrationSynthesize()` client
- `frontend/src/screens/NarrationStudio.tsx` — Synthesis section (button, progress, per-segment status)

**Tests:**
- `tests/test_app_narration.py` — add synthesis job tests
- Existing `tests/test_narration_synthesis.py` — already covers `synthesize_project()`

### Slice 4: Export integration (GUI-06.2.5 update)
**Files:**
- `frontend/src/screens/exportPresentation.ts` — update `narrationBlockerExplanation()` for GUI actions

**Tests:**
- `frontend/scripts/exportPresentation.checks.ts` — update CLI-only guard assertions where GUI actions now exist

---

## 8. Tests Required for Each Slice

| Slice | Backend tests | Frontend tests |
|---|---|---|
| 1. Engine config | `test_app_narration.py`: engines endpoint, voices endpoint, tts-config validation | `exportPresentation.checks.ts`: no new (pure TS) |
| 2. Approval | `test_app_narration.py`: approve endpoint, approval state transitions | `NarrationStudio.tsx` — no React tests exist (pure TS checks only) |
| 3. Synthesis | `test_app_narration.py`: synthesize job, progress, failure | No React tests exist |
| 4. Export integration | None | `exportPresentation.checks.ts`: updated blocker guidance tests |

All frontend checks run via `npm run check:export-presentation` etc. (pure TypeScript under Node, no React DOM).

Backend tests run via `python -m pytest tests/test_app_narration.py tests/test_tts_*.py tests/test_narration_*.py -q`.

---

## 9. Explicitly Deferred Functionality (GUI-06.4+)

| Item | Reason |
|---|---|
| Audio import workflow | Explicitly out of scope per task ("Unless reconnaissance identifies a necessary dependency, defer these to GUI-06.4") |
| Audio playback controls | Out of scope |
| Waveform visualization | Out of scope |
| Narration timeline editing | Out of scope |
| Timing-plan editing | Out of scope |
| Advanced audio trimming/synchronization | Out of scope |
| Provider engine (third-party TTS) | Backend supports it (`provider` engine), but GUI config for provider_spec is not prioritized |
| Job cancellation for synthesis | `JobManager` supports `cancellable` but no cooperative cancel hook in `synthesize_project` |

---

## 10. Design Principles Preserved

| Principle | How preserved |
|---|---|
| Local-first, no mandatory AI keys | All engines are local (SAPI5 system voices, sherpa-onnx local models) |
| SAPI5 default | SAPI5 listed first, no auto-download |
| Kokoro optional | Clearly marked optional, model files user-supplied |
| No automatic model downloads | `SHERPA_INSTALL_HINT` says "never downloaded automatically"; `resolve_sherpa_paths()` only reads |
| No silent fallback | Voice match is exact (id/name), no replacement; sherpa speaker ID validated against `num_speakers` |
| Distinct lifecycle stages | Draft → Save → Configure → Approve → Synthesize → Render |
| Existing scripts not lost | TTS config changes stored in approval; script edits don't delete audio; stale-write protection |
| No raw YAML exposure | All config through typed API/forms |

---

## 11. Immediate Next Step

Stop reconnaissance. Report findings above. Upon review, proceed to implement Slice 1 (engine configuration).
