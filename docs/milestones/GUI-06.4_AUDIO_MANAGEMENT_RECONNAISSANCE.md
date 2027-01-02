# Vouchreel GUI-06.4 — Per-scene Audio Management & Preview Reconnaissance Report

**Status:** Reconnaissance complete (read-only; no implementation)  
**Milestone:** GUI-06.4 (Per-scene Audio Management & Preview)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** Reusable narration/audio contracts, render integration, frontend structure, missing capabilities, schema implications, proposed implementation slices and test plan for per-scene/per-segment audio management (generated / imported / omitted).

---

## 1. Executive summary

The engine already has a **single, source-agnostic audio pipeline** for managed narration (script.yaml + `narration/audio.json`). Audio plan entries record the file, hash, duration and source (`generated` or `uploaded`), and `build_managed_plan()` → `audio_plan_from_managed_plan()` turns every plan segment whose status is `fits` or `overflow_allowed` into an `AudioCue(kind="narration", path, start_s, volume)` regardless of whether the audio came from TTS or from an import. The FFmpeg mix (`build_audio_filter()` in `vouchreel/audio.py`) combines all cues with one `amix`/`alimiter` graph, and final output validation (`validate_output()`) requires 1920x1080 @ 30 fps and an AAC audio stream when audio is present.

What GUI-06.4 is missing is therefore mostly **GUI/API exposure and presentation**, not engine pipeline work:

1. There is **no explicit per-segment audio mode** (generated / imported / omitted) in the GUI (the data model landed in GUI-06.4.1 via `ScriptSegment.audio_mode` and `effective_audio_mode()`; see the GUI-06.4.1 report). Today the mode is implicit: `ScriptSegment.disposition == "omitted"` (omitted), `ScriptSegment.uploaded_audio` set (imported), otherwise generated.
2. There is **no GUI/API-exposed import**. `import_audio()` exists in `vouchreel/narration.py` (backend + CLI only); no `NarrationService` method and no API route exist.
3. **Import alone does not materialize** an uploaded segment into `narration/audio.json`; the render preflight (`preflight_managed_narration()`) and render require a manifest entry for every non-omitted segment. The intended sequencing (import → synthesis materialization → re-approval → render) is the one the GUI read model already anticipates ("Uploaded audio has not been materialized by a synthesis run yet.").
4. **Mode switching / replacement is not exposed**: re-import for a step rebinds the segment to a new content-addressed path (old file is preserved); there is no action to switch a segment from imported back to generated or to omit a segment's audio deliberately.
5. **Playback/preview does not exist** in the GUI. No playback endpoint, no `<audio>` usage in the frontend, no playback UI in the Narration Studio. (A source-structure check currently forbids `<audio`/`<video`/`waveform`/`AudioContext` tokens inside `frontend/src/screens/NarrationStudio.tsx`, so any playback component must live in a separate file or that check must be deliberately updated.)
6. **The Overview "Audio" readiness group** reports combined counts (e.g. "N audio files available · all current") and does not distinguish generated vs imported vs missing vs stale vs omitted.
7. **Import rewrites `script.yaml`**, which changes the script speech hash (it includes `uploaded_audio` and the file's sha256) and therefore makes the existing approval stale; re-approval is required before synthesis/render.

The engine-side scenarios (all-generated, all-imported, mixed, omitted, missing imported audio, stale generated audio, replacement, timing, final audio validation) are already supported or detectable; the table in §3.6 maps each to existing evidence.

---

## 2. Existing narration contracts (reusable)

### 2.1 Project / Action / AudioOptions

- `Project` (vouchreel/config.py) carries `workflow: list[Action]`, `tts: NarrationTtsConfig | None`, `audio: AudioOptions` (`background`, `background_volume`, `narration_volume`), and `Action` fields relevant to narration: `narration: str | None` (legacy direct narration path per workflow action) and `narration_offset: float` (0..30, used as the per-segment timing offset).
- The project-level TTS configuration (`NarrationTtsConfig`) is the source for all generated audio: `resolve_synthesis_tts(project, approval, project_dir)` prefers the saved project `tts`, falling back to the legacy approval snapshot (GUI-06.3.2 decoupling).

### 2.2 `ScriptSegment` and disposition semantics

`ScriptSegment` (vouchreel/narration_script.py) fields: `id`, `step`, `text`, `status`, `review_reasons`, `overflow`, `provenance`, `uploaded_audio: str | None`, `disposition: Literal["required", "omitted"]`, `omission_reason`, `review_state`, `review_issues`.

- `disposition == "omitted"` means the step needs no narration audio: it has no text requirement, is excluded from synthesis, gets no manifest entry, is skipped by `preflight_managed_narration()` and `build_managed_plan()`, produces no audio cue, and imposes no timing constraints.
- Cross-field validation ties `omitted` to `status == "ready"` and empty `review_reasons`; `omission_reason` is only valid when omitted.
- There is **no** third disposition and **no** explicit "imported" flag on the segment; imported is expressed only by `uploaded_audio` being set (with provenance kind `"uploaded_audio"`).

### 2.3 Uploaded audio binding

- `segment.uploaded_audio` is a project-relative POSIX path (containment-checked); setting it requires `provenance.kind == "uploaded_audio"` and a non-empty path.
- Readability helpers (`_uploaded_audio_readable`) treat a missing/unreadable file as a review problem: `REASON_UPLOADED_AUDIO_MISSING`, and the segment goes `needs_review` (it also contributes to the script speech hash).
- `segment_content_problems()` and `segment_review_state()` treat an omitted segment as satisfied by disposition alone.

### 2.4 Approval and the script speech hash

- `check_approval()` states: `approved` / `not_approved` / `stale` / `invalid`. Approval binds `workflow_identity_sha256` and `script_speech_sha256`.
- `script_speech_sha256()` hashes per segment (ordered by step): `id, step, text, status, overflow, provenance_kind, uploaded_audio, uploaded_audio_sha256`. It includes `disposition: "omitted"` **only** when omitted (required segments keep the legacy hash shape so old approvals stay valid).
- Consequence: importing audio rewrites `script.yaml` (new `uploaded_audio` path + file sha), which makes the existing approval stale until re-approval.
- TTS setting changes (WPM/volume/voice/model) do **not** invalidate approval (GUI-06.3.2 decoupling).

### 2.5 TTS config, synthesis key, cache reuse

- `TtsConfig` is a strict model (engine, provider_spec, voice, model_dir, speaker_id, lexicon, options, settings_sha256).
- `synthesis_key_for(text, tts)` returns `(text_sha256, synthesis_key)` where the synthesis key binds `text`, the full TTS identity (engine, provider_spec, voice, options, settings_sha256).
- `_cache_hit()` reuses a generated entry only when source is `generated`, step matches, synthesis key + text_sha256 + settings_sha256 + engine/provider/voice/options match, the audio file hash matches, and probed duration matches within 0.01 s. Uploaded audio never calls a TTS provider and is never cache-reused.

### 2.6 `import_audio()` (vouchreel/narration.py:528-702)

Signature: `import_audio(project_path, *, step, file, text=None) -> ImportAudioResult`.

Behavior:
1. Loads project; validates `step` (1..len(workflow)) and finds the segment mapped to that step.
2. Probes the source via `probe_audio` (FFmpeg decode; requires decodable, duration-bearing audio stream).
3. Stages a copy in `narration/.staging/<uuid>`, re-probes the copy, and refuses if the file changed during copy.
4. Destination: `narration/step-NN/uploaded-<sha16><suffix>` (suffix from the source if it looks like an extension, else `.audio`). Refuses to overwrite an unrelated file at the target; same-content re-import reuses the existing target; a different file for the same step rebinds the segment (old file is left in place, not deleted).
5. Rewrites the segment: `text` (or keep existing), `status="ready"`, `review_reasons=[]`, provenance kind `"uploaded_audio"`, `uploaded_audio=relative`.
6. Atomically writes the script; rolls back the script and created target on failure.
7. Re-checks approval (will be stale because the script changed).
8. Returns `ImportAudioResult`: `step, segment_id, audio, audio_sha256, duration_s, source_file, approval_state, approval_reasons, codec, sample_rate, channels`.

Import alone does **not** create a manifest entry; the uploaded segment only becomes renderable after it is materialized into `narration/audio.json` (normally by `synthesize_project()`).

### 2.7 Audio manifest models (vouchreel/narration.py:217-334)

`AudioEntry` fields: `step`, `audio` (project-relative path), `audio_sha256`, `duration_s`, `source: Literal["generated","uploaded"]`, `status: Literal["generated"|"cached"|"uploaded"]`, plus provenance fields: `engine`, `provider_spec`, `voice`, `options`, `settings_sha256`, `text_sha256`, `synthesis_key`, `codec`, `sample_rate`, `channels`.
- For `source == "generated"`: `status` must be `generated|cached`, `engine` required, and `settings_sha256`, `text_sha256`, `synthesis_key` required.
- For `source == "uploaded"`: `status` must be `"uploaded"`.

### 2.8 `synthesize_project()` orchestration

Gating order: load project/script → approval must be `approved` → mapping validation → blockers (from `approval_blockers`) → resolve TTS → per segment:
- omitted → skipped (no manifest entry, no audio, `Action.narration = None`, excluded from result segments and counted in `SynthesizeResult.omitted`).
- `uploaded_audio` set → validated (path, probe, sha/duration taken from the file), entry `source="uploaded"`, `status="uploaded"`; no TTS provider call.
- otherwise → required text; try cache (`source="generated"`, `status="cached"` on reuse); else synthesize via the approved provider into staging, then commit entry with `source="generated"`, `status="generated"` (engine identity, settings_sha256, text_sha256, synthesis_key).
All staged files, manifest and project YAML commit atomically; any failure rolls back, so a job never reports partial success.

### 2.9 Readiness / planning helpers (vouchreel/narration_alignment.py)

- `preflight_managed_narration()`: fail-fast; for each non-omitted segment requires a manifest entry, path containment, file existence, probe success, audio hash match, and probed duration within 0.02 s of the manifest duration. Omitted segments are skipped. Missing manifest is an error unless all segments are omitted.
- `build_managed_plan()`: same gates plus timing evaluation via `evaluate_narration_window()` (offset from `action.narration_offset`); returns plan with per-segment records (`status` ∈ fits/overflow_*, missing_audio, probe_failed, stale_audio, omitted) and blocking errors.
- `audio_plan_from_managed_plan()`: emits one `AudioCue(kind="narration", path, start_s, volume)` for each segment whose status is `fits` or `overflow_allowed` with a non-empty audio path. Omitted/missing/probe-failed/stale segments produce no cue.

### 2.10 GUI read model (`NarrationService.audio_state()`)

Per segment (for the saved script, sorted by step): `disposition`, `uploadedAudio`, `available`, `freshness ∈ {current, stale, missing, omitted}`, `source ∈ {generated, uploaded, omitted}`, `audio`, `durationSeconds`, `codec`, `sampleRate`, `channels`, `engine`, `voice`, `settingsSha256`, `error`.

Grounding rules:
- omitted → `freshness: "omitted"`, `source: "omitted"`.
- no manifest entry → `freshness: "missing"`; if the segment only has `uploaded_audio` (file present) it is `available: true`, `source: "uploaded"`, but `freshness: "stale"` with error "Uploaded audio has not been materialized by a synthesis run yet." (import exists but manifest entry does not yet).
- manifest entry but file missing / hash mismatch → `stale` with an explanatory error.
- `source == "uploaded"` → `current` when the file matches the manifest.
- generated entries → `current` only when `entry.synthesis_key == synthesis_key_for(text, currentTts)`, `entry.text_sha256` is recorded and `entry.settings_sha256 == current tts settings_sha256`; otherwise `stale` with an explanatory error. Generated entries with no resolvable TTS config are `stale` ("No synthesis configuration is recorded…").

---

## 3. Render integration

### 3.1 Pipeline flow

`vouchreel/cli.py::render_project` → preflight stage: `is_managed_project()` → `preflight_managed_narration()` (raises on any validation failure). Capture (Playwright) → `FFmpegRenderer.render()`:
- Managed project: `build_managed_plan()` (aborts on blocking errors) → `audio_plan_from_managed_plan()` → active cues (start < video duration) → `mux_audio()` (if cues exist) → output validation (`validate_output()`: 1920x1080, 30 fps, AAC audio stream when audio is present; evidence audio facts `{"codec": "aac", "decode": "passed"}`).

Legacy (non-managed) projects use `plan_audio()` / `plan_render_audio()`; a missing legacy narration file is only a warning there.

### 3.2 Cue construction is source-agnostic

`build_audio_filter()` (vouchreel/audio.py:193-230) builds one input per active cue: `aresample=48000, aformat=sample_fmts=fltp:channel_layouts=stereo, asetpts=PTS-STARTPTS, atrim=duration=…, volume=…` plus `adelay={start*1000}:all=1` when start > 0. Multiple sources are combined by `amix=inputs=N:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95:level=0:latency=1`. The entry's `source` (generated/uploaded) is never consulted; any plan segment with status `fits`/`overflow_allowed` and a non-empty audio path contributes a cue.

### 3.3 Timing and alignment

- Per non-omitted segment: `offset_s = action.narration_offset`; `evaluate_narration_window()` computes start/end/available/slack/overflow against the scene window; violations are blocking plan errors.
- Omitted segments: no timing constraints.
- Offsets are deliberately excluded from the approval hash.

### 3.4 Audio validation (preflight / plan / read model)

Reuse points: `probe_audio()` (FFmpeg decode; duration), sha256 of the audio file vs `entry.audio_sha256`, and duration match within 0.02 s. These rules are shared by `preflight_managed_narration()`, `build_managed_plan()`, the GUI read model and the render path.

### 3.5 Scenario matrix

| # | Scenario | Engine status | Evidence |
|---|---|---|---|
| 1 | all-generated | Supported | generated entries in manifest; e.g. synthesis tests + render plan tests |
| 2 | all-imported | Supported (no TTS needed) | `test_synthesize_all_uploaded_works_without_provider_even_with_broken_tts_config`; `test_synthesize_mixed_uploaded_and_generated_bypasses_tts_for_uploaded` |
| 3 | mixed | Supported | one AudioPlan; source not consulted in cue construction |
| 4 | omitted segments | Supported | excluded from synthesis/manifest/preflight/cues; all-omitted allowed without manifest |
| 5 | missing imported audio | Detected (blocking) | `REASON_UPLOADED_AUDIO_MISSING`; preflight "audio file is missing"; GUI read model `stale`/`missing` |
| 6 | stale generated audio | Detected (blocking) | hash/duration mismatch → `stale_audio`; synthesis-key mismatch → GUI read model `stale` |
| 7 | replacement of imported audio | Supported at engine level | `import_audio()` rebinds `uploaded_audio`; `synthesize_project()` replaces the manifest entry |
| 8 | timing / alignment | Supported | `evaluate_narration_window()`; GUI-06.4 keeps timing editing out of scope |
| 9 | final audio-track validation | Supported | `validate_output()` (1920x1080, 30 fps, AAC when audio present) |

Missing for GUI-06.4 (all GUI-side): GUI import action, explicit mode switching, playback, and Overview audio-group distinction. Import alone (without a following synthesis materialization) does not satisfy the render preflight.

---

## 4. Frontend contracts

### 4.1 Three-section Narration Studio structure (must be preserved)

Sections (ids/classes enforced by source-structure checks): `narration-overview` ("Overview & Readiness"), `narration-script-approval` ("Narration Script & Approval", contains the single `id="narration-approval-title"` block), `narration-configuration` ("Narration Configuration & Synthesis", with `.narration-config-pane` for engine configuration and `.narration-synthesis-pane` for synthesis/audio). Per-segment rows exist in the Synthesis pane (`.narration-synthesis-row`: step · id, freshness chip, source tag "imported"/"generated", duration, error) and in the segment list/inspector of section 2. The segment editor facts currently show only the disposition and `uploaded_audio` ("None attached" otherwise).

### 4.2 Audio read model plumbing (already present)

- API: `api.narrationSynthesis()` → `GET /api/projects/narration/synthesis` returns `{job, result, audio}`; `api.narrationSynthesize()` → `POST /api/projects/narration/synthesize`.
- Types: `NarrationAudioState` (scriptAvailable, approval, blockers, tts, settingsSha256, engineAvailable, engineDiagnostic, canSynthesize, readyReasons, manifestError, segments) and `NarrationAudioSegment` (id, step, disposition, omissionReason, uploadedAudio, available, freshness, source, audio, durationSeconds, codec, sampleRate, channels, engine, voice, settingsSha256, error).
- `computeOverviewReadiness()` derives the Overview's Configuration / Approval / Audio readiness groups; the Audio group currently reports combined counts (status e.g. "Current"/"Stale"/"Missing"/"Not required"; detail e.g. "`N audio files available · all current`"). GUI-06.4 Phase 8 requires distinguishing generated audio, imported audio, missing audio, stale generated audio and omitted segments.

### 4.3 Existing check-script constraint (important for playback)

`frontend/scripts/check-narration-approval-presentation.mjs` (source-structure check) asserts that `frontend/src/screens/NarrationStudio.tsx` must **not** contain the tokens `<audio`, `<video`, `waveform`, or `AudioContext`. Therefore:
- Playback must be implemented in a **separate component file** (e.g. `frontend/src/components/NarrationAudioPlayer.tsx`) imported by NarrationStudio, or the check must be deliberately updated.
- No fake waveform: only real audio data/metadata; no invented durations.

### 4.4 Gaps in the frontend

- No import action, no file picking, no replacement/mode-switch actions.
- Segment list rows and segment editor facts lack audio details (mode, source, freshness, availability, duration, codec/sample rate/channels, error).
- Overview Audio group conflates generated/imported/missing/stale/omitted.
- No playback controls anywhere in the Narration Studio (deliberate for now: playback is GUI-06.4 scope per the GUI-06.3 recon "Explicitly Deferred Functionality" list).

---

## 5. Missing capabilities (gap list)

1. **Explicit per-segment audio mode** (generated / imported / omitted) with UI to set it; currently only implicit signals exist (GUI-06.4.1 adds the `audio_mode` model and `effective_audio_mode()`; the UI actions remain for a later slice).
2. **GUI/API-exposed import** (file selection → `import_audio()`); no route, no `NarrationService` method, no frontend API function.
3. **Materialization sequencing**: after import, the uploaded segment is not in the audio manifest until synthesis runs; render preflight blocks otherwise. Intended flow: import → (re-approval) → synthesize → render.
4. **Mode switching / replacement**: no action to switch a segment from imported back to generated, or from generated to imported, or to omit, without destroying the previous artifact; import rebinds without deleting the old file (engine behavior), but no deliberate per-segment action exists.
5. **Per-segment regeneration**: not exposed (synthesize is whole-manifest only).
6. **Playback/preview**: no playback endpoint/UI; metadata available in the read model but not surfaced per segment in the list/inspector.
7. **Overview audio distinction** (generated vs imported vs missing vs stale vs omitted) not present.
8. **Post-import re-approval** is required (import dirties the script hash).

Open question (needs a decision before implementation): how audio files are selected in the GUI. Existing dialog plumbing (`api.chooseFolder`) only picks folders; no file-picker contract was found. Options: (a) add a file-pick API/route (native picker), (b) use a folder + filename input, (c) keep import CLI-only. This must be resolved in Phase 3.

---

## 6. Schema implications and compatibility

Implemented (GUI-06.4.1) as an optional field on `ScriptSegment`:

```python
audio_mode: Literal["generated", "imported", "omitted"] | None = None
```

Compatibility rules:
- `None` (absent) means "derive": omitted if `disposition == "omitted"`; imported if `uploaded_audio` is set; otherwise generated (centralized in `effective_audio_mode()`).
- Explicit modes are validated against contradictory existing fields: `audio_mode="omitted"` requires `disposition="omitted"` and `uploaded_audio=None`; `audio_mode="imported"` requires `uploaded_audio` to be set and `disposition="required"`; `audio_mode="generated"` requires `uploaded_audio=None` and `disposition="required"`.
- Existing scripts load unchanged; serialization omits `audio_mode` when `None` (byte-stable legacy shape).
- The engine still derives behavior from `disposition`/`uploaded_audio` as before; `audio_mode` is the explicit UI-declared mode that must agree with those signals.
- An explicitly set `audio_mode` participates in `script_speech_sha256()`, so setting it (even to the inferred value) changes the script identity and invalidates an existing approval until re-approval.
- Switching modes must not delete previous artifacts: generated files stay on disk unless a regeneration explicitly replaces the manifest entry; imported files stay on disk unless a new import rebinds the segment.

---

## 7. Proposed implementation slices (bounded)

Slice 1 — Explicit audio mode model + import exposure:
- Add the additive `ScriptSegment.audio_mode` field (derived when absent) with validation/reconciliation.
- Expose import in the application layer: `NarrationService.import_audio(step, file, text=None)` delegating to `vouchreel.narration.import_audio`; API route `POST /api/projects/narration/import` (payload: step, text optional) plus a file-selection mechanism (decision needed, see §5).
- Import result surfaced (step, segment id, audio path, sha, duration, source file, codec/sample rate/channels, approval state).
- Import does not materialize into the manifest; document the required synthesize step.

Slice 2 — Mode switching and replacement UI (within the existing three sections):
- Per-segment audio details in the segment list rows and the segment editor facts (mode, source, freshness, availability, duration, codec/sample rate/channels, error).
- Actions per segment: import/re-import (replace), switch to generated (clear `uploaded_audio`, re-approve if needed), switch to omitted (set `disposition="omitted"`, confirm because it changes the script), restore omitted as required.
- Confirmation when an existing artifact could be affected; previous artifacts preserved unless regeneration explicitly replaces the manifest entry.
- Unsaved-change guards (`hasUnsavedScript`, `hasUnsavedConfiguration`, `synthesizing`) must gate mode changes, matching existing patterns.

Slice 3 — Overview & Readiness refinement:
- Audio readiness group distinguishes generated/imported/missing/stale/omitted (counts and status strings) instead of a combined count; a project with only omitted segments must report "Not required" and not block export.

Slice 4 — Playback/preview (separate component):
- A new component file (not `NarrationStudio.tsx`, to respect the source-structure check) rendering a real `<audio controls>` from the segment's artifact URL, with actual duration from the read model/manifest, stop on mode/segment switch or workspace close, and no waveform.

Slice 5 — Render integration verification (no engine pipeline changes expected):
- Confirm mixed-source render works end to end (existing engine tests + new mixed GUI tests); confirm omitted segments are not blocked; confirm stale generated audio is not rendered as current; confirm replacement of imported audio.

---

## 8. Test plan (focused)

Audio mode and model: generated/imported/omitted derivation; legacy compatibility (scripts without the new field); mode switching; artifact preservation; replacement failure behaviour.

Import: valid import; invalid format; missing file; unreadable file; duplicate/re-import (same content reuses target; different content rebinds); correct segment association; rollback on failure.

Playback and metadata: actual availability; duration where supported; source resolution (generated vs uploaded); missing artifact handling.

Freshness: generated audio stale after TTS setting changes; imported audio unaffected by TTS changes; script edits invalidate appropriate generated audio; omitted segments remain excluded.

Rendering: all-generated; all-imported; mixed sources; omitted segments; missing/stale audio; timing and final audio validation (reuse existing render test patterns).

Regression: existing narration suites (test_app_narration, test_narration_synthesis, test_narration_script, test_narration_alignment), frontend check scripts for narration/export presentation, tsc/vite build.

Per the testing policy, the full Python suite is **not** run in this milestone; it is deferred to final production QA.

---

## 9. Known constraints and risks

- Source-structure check forbids `<audio`/`<video`/`waveform`/`AudioContext` in `frontend/src/screens/NarrationStudio.tsx`; playback must be a separate component or the check must be updated deliberately.
- Import dirties the script hash → approval goes stale; re-approval is required before synthesis/render.
- Import alone does not create a manifest entry; the render preflight blocks until synthesis materializes uploaded audio.
- All-omitted projects are exempt from the audio manifest requirement (existing behavior, must be preserved).
- Mode changes must respect unsaved-change guards and must not silently delete existing artifacts.
- Timing/offset editing remains out of scope for GUI-06.4.

---

## 10. Files likely to change (implementation session)

- `vouchreel/narration_script.py` (additive `audio_mode` on `ScriptSegment`)
- `vouchreel/narration.py` / `vouchreel/app/narration.py` (import service method, API route wiring)
- `vouchreel/app/api.py` (import route)
- `frontend/src/types.ts`, `frontend/src/api.ts` (import API, audio mode types)
- `frontend/src/screens/NarrationStudio.tsx` (per-segment audio details, mode actions) — but without `<audio`/`<video`/`waveform`/`AudioContext` tokens
- `frontend/src/components/NarrationAudioPlayer.tsx` (new, playback)
- `frontend/src/screens/narrationApprovalPresentation.ts` (Overview Audio group distinction)
- `frontend/scripts/*` check modules and `frontend/scripts/check-narration-approval-presentation.mjs` (update only if playback is intentionally placed in NarrationStudio.tsx)
- Docs: this report, `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`, `docs/milestones/GUI-06.4_AUDIO_MANAGEMENT_REPORT.md`
