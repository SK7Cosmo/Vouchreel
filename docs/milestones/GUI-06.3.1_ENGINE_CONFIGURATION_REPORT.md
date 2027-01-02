# Vouchreel GUI-06.3.1 — Narration Engine Configuration Report

**Status:** Implemented  
**Milestone:** GUI-06.3.1 (Narration engine configuration)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** Project-level narration TTS engine configuration in Narration Studio — backend service, API routes, frontend Configuration section. No approval, synthesis, audio import, or playback in this slice.

---

## 1. Executive Summary

GUI-06.3.1 adds the ability to configure the narration text-to-speech engine entirely through the GUI, replacing the CLI-only `vouchreel narration approve --engine ...` workflow for configuration. Users can select SAPI5 (default), Kokoro/sherpa-onnx (optional), or a custom provider, configure engine-specific settings, validate before saving, and persist the configuration to the project YAML document.

Existing CLI contracts are fully preserved. No approvals, synthesis, or audio artifacts are created or modified by this slice.

---

## 2. Files Changed

| File | Change |
|------|--------|
| `vouchreel/config.py` | Added `NarrationTtsConfig` model and `tts` field to `Project` |
| `vouchreel/app/narration.py` | Added TTS configuration service methods: `current_tts`, `available_engines`, `sapi_voices`, `validate_tts_config`, `save_tts_config` |
| `vouchreel/app/api.py` | Added 5 API routes: GET/POST `/api/projects/narration/tts`, GET `/engines`, GET `/voices`, POST `/tts/validate`, POST `/tts/save` |
| `frontend/src/types.ts` | Added `TtsConfig`, `NarrationTtsState`, `EngineInfo`, `SapiVoice`, and response types |
| `frontend/src/api.ts` | Added typed API clients: `narrationTts`, `narrationEngines`, `narrationVoices`, `narrationValidateTts`, `narrationSaveTts` |
| `frontend/src/screens/NarrationStudio.tsx` | Replaced "Reserved" Configuration section with working engine configuration UI |
| `tests/test_app_narration.py` | Added 12 focused TTS configuration tests |
| `tests/test_contracts.py` | Updated `test_configuration_defaults_are_frozen` for new `tts: None` field |
| `docs/milestones/GUI-06.3.1_ENGINE_CONFIGURATION_REPORT.md` | This report (new) |

---

## 3. API Contracts Added

### `GET /api/projects/narration/tts`
Returns the current TTS configuration for the active project.

**Response:**
```json
{
  "tts": { "engine": "sapi", "voice": "Microsoft David", ... } | null,
  "settings_sha256": "c6d96f1...51" | null,
  "documentSha256": "a1b2c3...d4" | null
}
```

### `GET /api/projects/narration/engines`
Returns available TTS engines with availability diagnostics.

**Response:**
```json
{
  "engines": [
    { "engine": "sapi", "available": true, "diagnostic": null, "install_hint": null },
    { "engine": "sherpa", "available": false, "diagnostic": null, "install_hint": "Install ... vouchreel[tts-sherpa] ..." },
    { "engine": "provider", "available": true, "diagnostic": null, "install_hint": null }
  ]
}
```

### `GET /api/projects/narration/voices`
Returns available SAPI5 voices (Windows only).

**Response:**
```json
{
  "voices": [
    { "id": "HKEY_LOCAL_MACHINE\\...", "name": "Microsoft David", "languages": ["en-US"], "gender": "Male" }
  ]
}
```

### `POST /api/projects/narration/tts/validate`
Validates a proposed TTS configuration without saving.

**Request:** `{"config": {...}, "documentSha256": null}`  
**Response:** `{"config": {...}}` — validated configuration with `settings_sha256`

### `POST /api/projects/narration/tts/save`
Validates and saves a TTS configuration to the project document.

**Request:** `{"config": {...}, "documentSha256": "..."}`  
**Response:** `{"tts": {...}, "settings_sha256": "...", "documentSha256": "..."}`

---

## 4. Configuration Persistence Behavior

- **Storage:** TTS configuration is stored as a top-level `tts` mapping in the project YAML document (`workflow.yaml`), using the existing `update_project_document` persistence path.
- **Preservation:** Unrelated project fields (url, branding, audio, workflow, etc.) are preserved verbatim when saving TTS config.
- **Optimistic concurrency:** Save requires `documentSha256` matching the current project file hash; stale writes are rejected with `409 stale_document`.
- **Validation before save:** Every save validates the configuration through `create_tts_config()` before writing. Invalid configs return `400 invalid_tts_config` with structured error details.
- **No approvals created/modified:** Saving TTS config does not create, modify, or invalidate narration approvals. Approval staleness due to TTS config changes is handled at approval time by `check_approval()`.
- **No audio artifacts modified:** Existing generated narration audio is untouched.
- **Legacy compatibility:** Projects without a `tts` field load normally and report `tts: null`.

---

## 5. Validation Behavior

### SAPI5
- Requires explicit `voice` identity
- Accepts `options.rate` (integer 0-500) and `options.volume` (number 0-1)
- Rejects unknown options
- Voice must exist on the system (enumerated via `list_sapi_voices()`)

### Sherpa/Kokoro
- Requires `model_dir` (non-empty), `speaker_id` (non-negative integer), `lexicon` (non-empty list)
- Validates model directory structure: `model.int8.onnx` or `model.onnx`, `voices.bin`, `tokens.txt`
- Validates lexicon files exist and are readable
- Rejects `voice`, `provider_spec`, and `options` (not supported by sherpa)

### Provider
- Requires `provider_spec` (non-empty string)
- Accepts optional `voice` and `options`

---

## 6. Tests and Exact Results

### Backend tests added (12 tests in `tests/test_app_narration.py`)

| Test | Result |
|------|--------|
| `test_tts_current_reports_none_when_not_configured` | Passed |
| `test_tts_available_engines_returns_all_engines` | Passed |
| `test_tts_save_and_retrieve_sapi_config` | Passed |
| `test_tts_save_and_retrieve_sherpa_config` | Passed |
| `test_tts_save_preserves_unrelated_project_configuration` | Passed |
| `test_tts_save_rejects_invalid_sapi_config` | Passed |
| `test_tts_save_rejects_invalid_sherpa_config` | Passed |
| `test_tts_save_rejects_invalid_options` | Passed |
| `test_tts_digest_changes_when_settings_change` | Passed |
| `test_tts_save_conflict_on_stale_document` | Passed |
| `test_tts_validation_before_save` | Passed |
| `test_tts_legacy_project_without_tts_field` | Passed |

### Backend test suite
```
python -m pytest tests/test_app_narration.py tests/test_app_render.py tests/test_app_api.py tests/test_app_projects.py tests/test_app_persistence.py tests/test_app_jobs.py tests/test_app_workflow.py tests/test_app_presentation.py tests/test_app_verification.py tests/test_app_dialogs.py tests/test_app_file_policy.py tests/test_contracts.py tests/test_narration_script.py tests/test_narration.py tests/test_narration_alignment.py tests/test_narration_synthesis.py tests/test_tts_sherpa_config.py -q
# 332 passed, 2 skipped
```

### Frontend checks
```
npm run build                              # tsc --noEmit && vite build: passed
npm run check:export-presentation          # passed
npm run check:narration-draft              # passed
npm run check:workflow-draft               # passed
npm run check:presentation-draft           # passed
npm run check:verification-presentation    # passed
npm run check:layout-utilities             # passed
npm run check:dialog-requests              # passed
```

---

## 7. Known Limitations

| Limitation | Details |
|---|---|
| SAPI5 only on Windows | `list_sapi_voices()` and `SapiTtsProvider` require Windows + pyttsx3. Off-Windows, SAPI5 engine shows as unavailable with diagnostic message. |
| Sherpa requires runtime | Sherpa engine shows as unavailable if `sherpa_onnx` Python package is not installed. |
| No voice enumeration for sherpa | Sherpa speaker selection is by numeric ID only; no voice name enumeration from the model (consistent with existing backend). |
| No approval integration in this slice | TTS config changes do not trigger approval invalidation UI. Approval staleness from TTS config changes is detected at approval time by `check_approval()`. GUI approval flow comes in GUI-06.3.2. |
| No synthesis in this slice | Saving TTS config does not synthesize audio. Synthesis comes in GUI-06.3.3. |
| Provider engine is pass-through | Provider configuration accepts `provider_spec` but does not validate the provider exists (consistent with existing CLI behavior — provider resolution happens at synthesis time). |
| Frontend not browser-tested | No React/WebView2 UI tests exist for the Configuration section (consistent with existing frontend testing approach — pure TS checks only). |

---

## 8. Manual WebView2 Verification Still Required

1. Open Narration Studio → Configuration section
2. Verify SAPI5 engine is selected by default (if on Windows with pyttsx3)
3. Verify voice dropdown populates from backend `voices` endpoint
4. Verify engine-specific fields show/hide correctly when switching engines
5. Verify Save persists configuration and shows "Configured" state
6. Verify validation errors display for invalid configurations (e.g., SAPI without voice)
7. Verify sherpa/Kokoro diagnostics show when sherpa runtime is unavailable
8. Verify configuration persists across page reloads

---

## 9. Documentation Updates

### `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`
Updated GUI05-QA-01 evidence reference to include TTS configuration. Updated GUI06-QA-02 evidence to reference `tests/test_app_narration.py` TTS config tests. Updated GUI06 snapshot to reflect GUI-06.3.1 implementation. All cases remain `Planned` (no execution pass performed).

### `docs/milestones/GUI-06.3_NARRATION_CONFIGURATION_SYNTHESIS_RECONNAISSANCE.md`
Existing reconnaissance report remains accurate; this slice implements Slice 1 (engine configuration) as proposed.
