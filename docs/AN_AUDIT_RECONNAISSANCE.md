# AN Audio Pipeline Reconnaissance

**Repository:** Vouchreel  
**Branch:** `render_export_studio`  
**Commit inspected:** `05c1ac5` (`GUI Remediation`)  
**Date:** 2027-01-01  
**Scope:** Read-only investigation of narration/audio end to end, prompted by an observed generated walkthrough MP4 without an audio track even though an original screen recording reportedly contained audio. No source, schema, CLI, test, or runtime changes were made; the only file added is this report.

## Classification legend

- **Confirmed defect** - implementation contradicts the documented/intended contract.
- **Missing test coverage** - behavior is not exercised by an automated test at the relevant boundary.
- **Intended limitation** - behavior is explicitly documented or deliberately absent in the current scope.
- **Runtime-unverified** - not observable from the repository artifacts or tests run; requires the original media/project or a live GUI session.
- **No issue found** - inspected behavior matches the implementation/docs and no defect is established.

---

## 1. Executive findings

1. **The inspected generated walkthrough is genuinely video-only, but that is expected for the project that produced it.**  
   `examples/output/render/run-20270101T065044Z-ce9934/walkthrough.mp4` has one H.264 video stream and no audio stream. Its `resolved-project.json` requests no audio: `audio.background` is `null` and every workflow step has `narration: null`. `FFmpegRenderer` therefore follows the designed silent path (`-an`, concat only, no mux). **No defect in the audio-planning, muxing, or validation path is established for this artifact.**

2. **Vouchreel does not capture screen, application, system, or microphone audio.**  
   `PlaywrightCapture` records browser video only (`record_video_dir` / `record_video_size`); Playwright offers no audio-recording option in this path. `RecordingSession` is a passive interaction/event observer with no audio or video capture. The raw Playwright WebM inspected is likewise video-only.

3. **Vouchreel has no input path that accepts an external screen recording or preserves its audio.**  
   The project schema, capture provider contract, CLI, renderer, and GUI have no "source recording" or "source audio" field. Vouchreel re-executes a workflow in a browser and supplies audio only from configured project assets. Preserving audio from an original screen recording is therefore **not implemented**; it is an intended scope limitation, not a regression in the current pipeline.

4. **Audio that *is* implemented comes from two project-configured sources:**
   - per-step narration audio files (`workflow[].narration` + `narration_offset`), either user-supplied/imported or produced beforehand by the explicit narration CLI (`narrate --provider` or the assisted `narration` workflow);
   - optional background music (`audio.background`) with `background_volume` and `narration_volume`.

   When usable cues exist, the renderer copies the silent video and muxes a mixed 48 kHz stereo AAC track. Rendering never auto-generates narration from workflow text.

5. **The example project has no narration configured, no narration sidecars, and no background track, so no audio cues exist and no mux occurs.**  
   That matches the documented default: `docs/architecture.md` ("Projects without usable audio cues ... take the original path with `-an`"), `docs/validation.md` ("silent authored workflows"), and `docs/roadmap/IMPLEMENTATION_PLAN.md` ("browser recordings are silent ... Audio and narration are supplied through project configuration or explicit narration synthesis").

6. **Independent GUI/visibility finding:** the Export Workspace read model and TypeScript types carry `output.audio` and `visual.warnings/notes`, but `frontend/src/screens/ExportWorkspace.tsx` (`OutputFacts`) displays none of them. Even though the backend truthfully reports `audio: null` and any audio-plan warnings, the GUI does not show an "audio absent" state or missing-audio warnings. This is a **confirmed defect against the GUI-05 output-facts design**, but it is **not** the cause of the missing audio stream in the MP4.

7. **Minor documentation drift:** `docs/architecture.md` §Audio planning and composition says missing assets and overlong clips produce warnings, never errors. Current code makes overflow a blocking error (`AudioPlan.errors`, `NarrationError`) and existing tests confirm blocking. This is a documentation inconsistency, not an audio-output defect.

### Finding classification summary

| ID | Finding | Classification |
|---|---|---|
| F-01 | Inspected example MP4/raw WebM are video-only; example project requests no audio | No issue found |
| F-02 | Browser capture and passive recording cannot capture screen/app/mic audio | Intended limitation |
| F-03 | No ingest/preservation of audio from an external screen recording or source media | Intended limitation |
| F-04 | Engine supports configured narration/background audio, cue planning, AAC mux, validation | No issue found |
| F-05 | No automatic narration during render; GUI Narration Studio (GUI-06) is disabled/planned | Intended limitation |
| F-06 | Configured but missing audio files warn and skip the cue; render can still succeed silently | Intended limitation |
| F-07 | Export OutputFacts omits `output.audio` and visual warnings/notes required by GUI-05 design | Confirmed defect |
| F-08 | No full-pipeline test for configured-but-missing audio warnings through render/service/UI; no GUI E2E audio test | Missing test coverage |
| F-09 | Original user screen recording and any non-repo/GUI render with configured audio were not available to inspect | Runtime-unverified |
| F-10 | Architecture doc says overlong narration only warns; code blocks overflow | Confirmed defect (documentation only) |

---

## 2. Current audio architecture and data flow

### 2.1 Audio sources: supported, planned, and absent

| Audio category | Status | Evidence |
|---|---|---|
| **Captured screen/application/system/mic audio** | **Absent by design** | `browser.py` records video only; `recording.py` logs DOM interactions only; `docs/architecture.md` lists "audio capture in the browser recorder" as out of scope; `docs/milestones/M2_6_RECORDING_DESIGN.md` excludes audio/AV capture. |
| **Audio from an original/source screen recording** | **Absent** | No schema field or CLI/GUI input for source video/recording; `CaptureProvider` returns footage used only as a video stream; renderer encodes body with `-an`; `docs/roadmap/IMPLEMENTATION_PLAN.md` states browser recordings are silent and audio is supplied via project config or narration synthesis. |
| **Narration generated from workflow content** | **Supported only through explicit CLI preparation; not automatic in render; no GUI yet** | Legacy `Action.narration` path plus `narrate --provider` (`vouchreel/narration.py::narrate_project`), and managed assisted narration CLI (`narration draft/review/approve/synthesize/import-audio/preview`). Render only reads existing `Action.narration` files (or managed plan). `render`/`generate` never invoke TTS. Narration Studio is disabled/Upcoming (`Workspace.tsx`). |
| **User-supplied/imported narration audio** | **Supported (engine/CLI)** | `Action.narration` path resolved relative to YAML; `narration import-audio` copies/validates uploaded audio into the project and updates the managed narration flow. GUI import is planned under GUI-06. |
| **Background music** | **Supported (engine/config); no GUI file selector** | `AudioOptions.background`, `background_volume`, `narration_volume`; renderer loops background with `-stream_loop -1`, mixes with narration, AAC output. Presentation Editor edits volumes only and preserves the configured background path. |
| **Captions/subtitles** | **Not audio** | `captions.ass`/`walkthrough.srt` are text/subtitle sidecars; no speech synthesis or forced alignment. |

### 2.2 End-to-end data flow

1. **Load/validate project.** `vouchreel/config.py::load_project` resolves relative audio paths (`audio.background`, each `Action.narration`) against the YAML directory. Defaults are no audio: `background=None`, volumes `0.15` / `1.0`; `Action.narration=None`; `narration_offset=0`.
2. **Render orchestration.** `vouchreel/cli.py::render_project` optionally runs managed-narration preflight (only if `is_managed_project(project)` returns a source), writes `resolved-project.json` when requested by the GUI, runs capture, renders, then runs `validate_output`.
3. **Capture.** Default `PlaywrightCapture.capture` creates a browser context with `record_video_dir` and `record_video_size`; it writes a raw WebM, `events.jsonl`, and optional keyframes, returning `CaptureResult(footage, events, duration)`. No audio artifact or audio field exists in the contract.
4. **Compose/encode.** `FFmpegRenderer.render` derives scenes; selects:
   - managed plan via `build_managed_plan(...)` if managed narration sidecars exist, or
   - legacy plan via `plan_render_audio(...)` otherwise.
   If the plan has blocking errors (`AudioPlan.errors` or managed `blocking_errors`), rendering raises `NarrationError`. Opening, body, and closing segments are encoded with `ENCODE`, which includes `-an`, then concatenated by stream copy into a silent `walkthrough.mp4`.
5. **Optional audio mux.** Only if `audio_plan.cues` exists and at least one cue starts before total duration does `mux_audio` run. It invokes FFmpeg once more to copy the video stream and encode a mixed 48 kHz stereo AAC track at 192 kbps (`aresample`/`aformat`/`atrim`/`volume`/`adelay`, `amix normalize=0`, limiter), then atomically replaces `walkthrough.mp4`.
6. **Diagnostics and validation.** `visual-report.json` records `audio: {enabled, cues, warnings}` (and `narration` for managed projects). `validate_output` maps `0:v:0` and optional `0:a:0?`; if an audio stream exists it must decode and be AAC, and evidence gets `audio: {codec: "aac", decode: "passed"}`. Video-only output passes validation and evidence omits `audio`.
7. **GUI read model/export.** `vouchreel/app/rendering.py` delegates to `cli.render_project`, persists terminal `render-run.json` with `output.audio` copied from evidence (`null` when silent) and `output.visual` containing warnings/notes, and serves it via the API. `frontend/src/screens/ExportWorkspace.tsx` currently displays only duration, resolution, frame rate, file size, optional steps/assertions - **not** audio or warnings/notes.

---

## 3. Relevant modules, classes, and functions

| Path | Relevant symbols / role |
|---|---|
| `vouchreel/config.py` | `Action.narration`, `Action.narration_offset`, `AudioOptions`, `Project.audio`, `load_project` path resolution. No source-video/source-audio field. |
| `vouchreel/interfaces.py` | `CaptureResult(footage, events, duration)`, `CaptureProvider.capture`, `Renderer.render`. No audio channel or source-media ingest. |
| `vouchreel/browser.py` | `PlaywrightCapture.capture`; only `record_video_dir`/`record_video_size`; returns `CaptureResult(Path(video.path()), ...)`. |
| `vouchreel/recording.py` | `RecordingSession` passive interaction observer; writes `events.jsonl`; no A/V capture. |
| `vouchreel/audio.py` | `AudioCue`, `AudioPlan`, `plan_audio` (missing-file warnings, cue timing, overflow errors), `build_audio_filter`, `build_audio_mux_args` (AAC, loop background, `amix`). |
| `vouchreel/audio_probe.py` | `probe_audio` used to measure existing narration durations; probe error blocks rendering through `plan_render_audio`. |
| `vouchreel/render.py` | `ENCODE` (`-an`), `plan_render_audio`, `mux_audio`, `FFmpegRenderer.render`, `validate_output`. Selects managed vs legacy audio plan and gates mux on active cues. |
| `vouchreel/cli.py` | `render_project` (preflight/capture/render/validate), `render`, `narrate`, `narration draft/review/approve/synthesize/import-audio/preview`. Render has no audio-generation or source-media flag. |
| `vouchreel/narration.py` | Explicit provider narration orchestration (`narrate_project`), managed narration artifacts/manifest/import helpers. |
| `vouchreel/narration_script.py` | Script model, approval checks/integrity, hash-bound invalidation. |
| `vouchreel/narration_alignment.py` | Managed plan (`build_managed_plan`), preview, `preflight_managed_narration`, `is_managed_project`; maps managed plan to audio cues. |
| `vouchreel/tts.py`, `vouchreel/tts_sherpa.py` | Optional SAPI/sherpa TTS adapters; explicit narration workflows only, never loaded by normal render. |
| `vouchreel/app/rendering.py` | `_default_runner` calls `cli.render_project`; `_default_preflight_runner` runs `doctor.run_checks` + read-only managed narration preflight; `_normalize_evidence`, `_validate_audio`, manifest validation/copying. |
| `vouchreel/app/api.py` | Render routes and read model; serves artifacts; no audio-specific write/control. |
| `frontend/src/screens/Workspace.tsx` | `narration` section `enabled: false` -> renders `Upcoming`. Shows narrated-step count from project config only. |
| `frontend/src/screens/PresentationEditor.tsx` | `AudioFields` edits background/narration volumes only; explicitly preserves configured background path and states when none is configured. |
| `frontend/src/screens/ExportWorkspace.tsx` | `OutputFacts` displays duration/resolution/fps/size/steps/assertions; omits audio and visual warnings/notes. |
| `frontend/src/screens/exportPresentation.ts` | Pure export presentation helpers; no audio presentation helper. |
| `frontend/src/types.ts` | `RenderOutputFacts.audio: { codec, decode } | null`; `visual` contains summary/warnings/notes. |
| `docs/architecture.md` | §Audio planning and composition; known limitation "the recorder does not capture audio yet"; out-of-scope list includes "audio capture in the browser recorder"; §Timing/scope says silent videos. |
| `docs/validation.md`, `docs/roadmap/IMPLEMENTATION_PLAN.md` | Silent authored workflows / silent browser recordings; audio supplied via project config or explicit synthesis. |
| `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` | GUI-06 Narration Studio planned; GUI-07 explicitly says no camera/audio meter. |
| `docs/milestones/M2_6_RECORDING_DESIGN.md` | Recording design excludes audio/AV capture. |
| `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md` | Specifies OutputFactsCard should display audio and visual warnings/notes; background audio presence not a doctor check, warnings surface via `visual-report.json`. |
| Tests inspected | `tests/test_audio.py`, `tests/test_audio_render.py`, `tests/test_narration.py`, `tests/test_narration_alignment.py`, `tests/test_narration_script.py`, `tests/test_narration_synthesis.py`, `tests/test_render_stages.py`, `tests/test_app_render.py`, `tests/test_recording.py`, `tests/test_capture.py`, `tests/test_contracts.py`, `tests/test_orchestration.py`, `tests/test_cli.py`, plus TTS test names/contents. |
| Artifacts inspected | `examples/workflow.yaml`; `examples/output/render/run-20270101T065044Z-ce9934/{resolved-project.json,walkthrough.mp4,raw/*.webm,ffmpeg.log,validation.log,visual-report.json,report.json,render-run.json}`; second example run `run-20270101T065507Z-f79608`; `output/render-validation-before/*` and `output/render-validation-after/*` (MP4s/WebMs, reports). |

---

## 4. Expected versus observed behavior

| Scenario | Expected under current design | Observed in repository | Classification |
|---|---|---|---|
| Render example project with no audio config | Silent MP4; 4 video-only FFmpeg calls; validation passes with no `audio` key; manifest `audio: null` | Exactly that: `walkthrough.mp4` video-only; `visual-report.json` `audio.enabled=false`; `render-run.json` `audio: null`; `report.json` has no `audio`; `ffmpeg.log` shows 4 invocations and `audio:0KiB` | No issue found |
| Raw browser capture | Video-only WebM | Raw WebM has one VP9 video stream, no audio | Intended limitation |
| Source recording had audio | Not supported: Vouchreel does not ingest source media or preserve its audio | No schema/CLI/capture path found; pipeline starts from a fresh live capture | Intended limitation |
| Configured narration/background exists and fits | Mux AAC audio into video; sync narration to scene start; loop background; validation reports AAC passed | Engine verified by real-FFmpeg tests (`test_narrated_project_has_aac_audio_synced_to_scene_start`, `test_background_overlapping_narration_is_mixed`); no configured-audio artifact checked into repo | No issue found (engine); runtime-unverified for real GUI-produced files |
| Configured narration/background file is missing at render time | `plan_audio` warns and skips that cue; if no other cues exist, output remains silent; validation does not require audio | Planner warning covered by unit test; no full render/API/UI test; Export UI hides warnings (see F-07) | Intended limitation (engine) + Missing test coverage + Confirmed UI defect |
| Narration from workflow caption/text without explicit narration run | Render must not auto-synthesize; only explicit `narrate`/assisted narration prepares files | Render invokes no TTS/provider; example project has no narration files/sidecars | Intended limitation |
| GUI Narration Studio | Not implemented yet | `Workspace.tsx` marks `narration` disabled/`Upcoming`; checklist marks GUI-06 planned | Intended limitation |
| GUI Output Facts for a completed render | Show audio facts and visual warnings/notes from backend truth, including honest absent-audio state (per GUI-05 recon) | Backend/API carries `output.audio` and `visual`; OutputFacts renders neither audio nor warnings/notes | Confirmed defect (visibility, non-causal) |

---

## 5. Root cause for the observed missing audio track

**Established for the inspected example render:**

1. The project had **no audio inputs** (`audio.background: null`; all 11 steps `narration: null`).
2. Browser capture produced a **video-only raw WebM**.
3. The renderer encoded all video segments with **`-an`** and concatenated them.
4. Because the planned cue list was empty, **`mux_audio` was never called** - the log shows only opening/body/closing/concat (4 FFmpeg invocations, `audio:0KiB`).
5. `validate_output` treats audio as optional, so video-only output validates and omits `audio` evidence; the GUI manifest stores `audio: null`.
6. The Export UI does not display that `audio: null` or the (empty) warnings, so the silent result is only visible by playing the file or inspecting artifacts.

**Not the root cause:** a broken audio mix/mux, AAC validation bug, or an audio stream being accidentally stripped from a supplied recording. No such path was exercised, because no audio entered the pipeline.

**Why the "original screen recording" audio is absent:** Vouchreel does not use an existing screen recording as input and does not capture audio during browser replay. Its recorder and Playwright capture are video-only. Audio must be added explicitly as project narration/background assets or via the separate narration/import pipeline.

---

## 6. Evidence from tests and actual render artifacts

### 6.1 Actual render artifacts

Inspected example project `examples/workflow.yaml` and run `examples/output/render/run-20270101T065044Z-ce9934`:

- `examples/workflow.yaml` contains no `audio` block and no `narration` entries.
- `resolved-project.json`:
  - `audio`: `{ "background": null, "background_volume": 0.15, "narration_volume": 1.0 }`
  - every workflow step: `"narration": null`, `"narration_offset": 0.0`
  - no narration sidecar directory exists under `examples/` or `output/`.
- `visual-report.json`: `"audio": { "enabled": false, "cues": [], "warnings": [] }`.
- `report.json`: video metadata (`duration_seconds: 77.83`, `resolution: [1920,1080]`, `fps: 30`, `decode: "passed"`, `bytes: 2559966`, steps/assertions, visual summary); **no `audio` key**.
- `render-run.json`: `"status": "succeeded"`, `"output": { ..., "audio": null, ... }`.
- `ffmpeg.log`: opening/body/closing encodes each show `audio:0KiB`; final concat maps `Stream #0:0 -> #0:0 (copy)` only; no filter graph or audio mux invocation.
- `validation.log`: input has only stream `#0:0` video; mapping `Stream #0:0 -> #0:0`; output `audio:0KiB`.
- `ffprobe` on `walkthrough.mp4`: only `index=0`, `codec_type=video`, `codec_name=h264`, 1920x1080, 30/1 fps, duration 77.833333 s.
- `ffprobe` on `raw/page@150cbb5e5c440ec037825627d3238649.webm`: only `index=0`, `codec_type=video`, `codec_name=vp9`, 1600x900, 25/1 fps, duration 67.04 s.
- Second example run `run-20270101T065507Z-f79608` and validation runs `output/render-validation-before` / `output/render-validation-after`: all inspected MP4/WebM files had video streams only; `visual-report.json` for the second example run also has `audio.enabled=false`.

Commands used (repo root, PowerShell):

```powershell
ffprobe -v error -show_entries stream=index,codec_type,codec_name,width,height,r_frame_rate:format=duration,size -of default=noprint_wrappers=1 examples\output\render\run-20270101T065044Z-ce9934\walkthrough.mp4
ffprobe -v error -show_entries stream=index,codec_type,codec_name,width,height,r_frame_rate:format=duration,size -of default=noprint_wrappers=1 examples\output\render\run-20270101T065044Z-ce9934\raw\page@150cbb5e5c440ec037825627d3238649.webm
ffmpeg -hide_banner -i <each .mp4/.webm under output/ and examples/>
```

### 6.2 Automated tests run

```powershell
.venv\Scripts\python.exe -m pytest tests\test_audio.py tests\test_audio_render.py tests\test_narration.py tests\test_narration_alignment.py tests\test_narration_synthesis.py tests\test_render_stages.py tests\test_app_render.py -q
# 178 passed in 130.46s

.venv\Scripts\python.exe -m pytest tests\test_narration_script.py -q
# 35 passed in 12.12s

.venv\Scripts\python.exe -m pytest tests\test_recording.py tests\test_capture.py tests\test_contracts.py tests\test_orchestration.py tests\test_cli.py -q
# 138 passed in 126.18s
```

Total: **351 passed**, 0 failed. Optional environment-dependent TTS smoke tests (`test_tts_sapi_smoke.py`, `test_tts_sherpa_smoke.py`) were not run.

Relevant passing coverage:

- **Silent render path:** `test_audio_render.py::test_silent_project_keeps_existing_render_path` uses real FFmpeg, asserts 4 calls, no audio stream/evidence, and `visual-report.json` `audio.enabled=false` with empty cues/warnings.
- **Narration sync:** `test_narrated_project_has_aac_audio_synced_to_scene_start` uses real FFmpeg and real decoded PCM to assert AAC evidence, cue start offset, volume, and audible energy only at the expected window.
- **Background + narration mix:** `test_background_overlapping_narration_is_mixed` verifies looping, 3-input `amix`, AAC, cue metadata, and audio energy at start/end/overlap without clipping.
- **Overflow blocking:** `test_legacy_overflow_blocks_before_rendering` verifies oversized narration raises before FFmpeg runs.
- **Audio codec validation:** `test_validate_output_requires_aac_when_audio_present` verifies non-AAC audio is rejected.
- **Planner behavior:** `test_audio.py` covers defaults, path resolution, cue ordering, missing-file warnings, overflow/body/total warnings, and unknown-duration skip behavior.
- **Managed narration:** `test_narration_alignment.py` covers preflight blocking before capture on stale/missing/tampered sidecars and managed render plan enforcement; `test_narration_script.py` covers approval integrity.
- **Render service/GUI backend:** `test_app_render.py` covers evidence-to-output-facts mapping including `audio` (`{"codec":"aac","decode":"passed"}` in success fixture, `None` when optional evidence omitted), manifest validation, failure mapping, artifacts, preflight, and CLI delegation.
- **Capture/recording contracts:** `test_recording.py`, `test_capture.py`, `test_contracts.py`, `test_orchestration.py`, `test_cli.py` all pass.

### 6.3 Confirmed GUI display gap evidence

- `vouchreel/app/rendering.py`: `_normalize_evidence` copies `"audio": _validate_audio(evidence.get("audio"))` and `"visual": _normalize_visual(...)` into output facts; manifest validation/read-back preserves both.
- `frontend/src/types.ts`: `RenderOutputFacts` declares `audio: { codec: string; decode: string } | null`; `visual` includes `warnings` and `notes`.
- `frontend/src/screens/ExportWorkspace.tsx::OutputFacts` renders only duration, resolution, frame rate, file size, optional steps passed/assertions passed. No audio fact, no warnings/notes.
- `docs/milestones/GUI05_RENDER_EXPORT_RECONNAISSANCE.md` §OutputFactsCard specifies displaying `audio` plus visual warnings/notes; GUI05-QA-03 expects comparison with audio AAC/passed or absent and visual warnings/notes.
- No frontend check or backend service test asserts that audio/warnings are rendered by the UI; `test_app_render.py` only verifies the read-model data.

---

## 7. Unsupported or unverified behavior

### Unsupported by current implementation/scope

- Capturing screen, application, system, or microphone audio in Playwright capture or passive recording.
- Accepting/importing an existing screen recording as a render source and preserving/muxing its audio.
- Automatic TTS/narration generation during `render`/`generate`; narration requires prior explicit `narrate`/assisted narration steps.
- Selecting/uploading background music from the GUI (engine config supports the field; Presentation Editor only edits volumes and preserves the existing path).
- Audio ducking, crossfade/fade-in-out, word-level caption alignment, and waveform generation (documented limitations; timeline waveform must not be faked).
- GUI-06 Narration Studio controls/import/playback; GUI-07 Recording Studio.

### Runtime-unverified

- The original screen recording referenced in the report was not present in the repository, so its audio stream could not be compared directly with Vouchreel output.
- No repository render artifact exists with configured narration/background audio; the configured-audio path is verified by real-FFmpeg automated tests, not by an inspected GUI run artifact.
- Real configured-audio render through the desktop GUI/API and audio playback inside packaged WebView2 were not executed in this read-only pass.
- Optional SAPI/sherpa smoke tests and local model/voice availability were not exercised.
- If a user-specific project *did* configure narration/background files and still produced silent video, the next diagnostic artifacts would be its `resolved-project.json`, `visual-report.json` warnings, `render-run.json`, and `ffmpeg.log`; that case cannot be judged from the inspected example.

---

## 8. GUI-06 implications

1. **Scope clarity:** GUI-06 (Narration Studio) is planned, and its checklist scope is script editing, approval integrity, synthesis/import/playback, and real-plan timelines. It should not imply captured screen/mic audio or source-recording audio preservation; those remain unsupported/out of scope unless a separate product decision adds them.
2. **Provenance honesty:** display whether narration/background audio is absent, configured legacy, or managed/approved; distinguish missing configured files from valid audio and from generated/imported audio. No fabricated waveform, timings, or status.
3. **Render readiness honesty:** managed narration has strict approval/plan preflight before capture; legacy configured `Action.narration` / `audio.background` files are probed/validated during planning and missing files only warn, so GUI-06/Export must not promise the render will contain audio if cues will be skipped. Surface actual warnings and resulting `output.audio` state.
4. **Fix visibility first:** the Export OutputFacts omission (F-07) directly undermines GUI-06's ability to communicate audio outcome. Showing `output.audio` (`codec/decode` or explicit "No audio track") and visual warnings/notes would make silent renders and missing-audio warnings visible without changing engine behavior.
5. **Preview/playback:** once GUI-06 adds audio import/playback, serve project-scoped audio through authenticated artifact access and use real plan data for timeline/preview; do not infer audio presence from config alone.
6. **No automatic generation assumptions:** GUI-06 synthesis should remain an explicit tracked job with approval constraints; Export remains a consumer of prepared audio and must not silently invoke TTS.

---

## 9. Minimal corrective scope if a defect is confirmed

- **For the observed silent example MP4:** no corrective scope. The project requested no audio; the engine's silent path and validation are working as designed. Do not add synthetic/default audio to all renders.
- **For the confirmed Export UI gap (F-07):** minimal fix is limited to `frontend/src/screens/ExportWorkspace.tsx`: render `output.audio` from the existing read model (including an explicit absent-audio state) and display `output.visual.warnings` / `notes` when present. Backend API/read-model data already carries these fields; no schema or engine change is needed. Add a pure helper/check and/or UI test; ideally fix before or alongside GUI-06 so audio status is visible.
- **For the documentation inconsistency (F-10):** correct the sentence in `docs/architecture.md` §Audio planning and composition to state that overflow/overlong narration is a blocking error, while missing files remain warnings. Documentation-only change.
- **If the product requirement is to preserve audio from an original screen recording or capture mic/system audio:** that is not a minimal bug fix. It requires a product/design decision and new scope across input/ingest schema, audio capture/import, renderer muxing/sync, and GUI, and conflicts with current documented out-of-scope statements. Existing explicit options remain: supply per-step narration files (`Action.narration`), background music (`audio.background`), or prepare narration via the existing CLI/import pipeline before rendering.

---

## 10. Recommended regression tests

1. **Configured audio full-pipeline test:** run `cli.render_project` with a custom capture fixture and real FFmpeg for a project with `Action.narration` and/or `audio.background`; assert `validate_output` returns `audio: {codec: "aac", decode: "passed"}`, `visual-report.json` cue metadata, output stream contains AAC, and GUI evidence mapping preserves it. (Existing renderer tests cover chunks of this; add orchestration/report-level coverage.)
2. **Configured-but-missing audio test:** project references a missing narration/background file; assert video renders silently with no mux, `visual-report.json` contains the missing-file warning, `render-run.json` has `audio: null`, and the UI/API surfaces the warning once F-07 is fixed. This codifies current warning behavior and catches silent-loss regressions.
3. **Source-footage audio non-preservation test (documenting intended limitation):** feed a capture footage MP4 that itself contains an audio stream into `FFmpegRenderer` with no project audio; assert `-an` output is video-only. This makes explicit that Vouchreel does not preserve footage/source audio; update only if product scope changes.
4. **OutputFacts display test:** add a frontend pure helper check (e.g., audio-facts label for `null` vs AAC and warning/note visibility) and/or a UI/component assertion that `OutputFacts` renders audio state and warnings/notes from real API-shaped data. Include the `audio: null` silent case and non-empty warning case.
5. **Preflight/config warning alignment test (guardrail):** if legacy narration/background missing-file visibility is added to preflight or GUI-06 readiness, test that missing legacy files are reported honestly as warnings without fabricating a blocking failure (or blocking only if product decides to change policy).
6. **Managed narration end-to-end:** retain preflight-before-capture and stale/tampered/missing-audio blocking tests; add a render-level test asserting managed cue timing and overflow/blocking behavior after fresh capture drift if not already covered.
7. **Packaged manual/integrated check:** render a disposable project with configured narration/background in the GUI, confirm `output.audio` AAC passed and warnings/notes display, play audio in WebView2, and verify a no-audio project displays an explicit silent/no-audio state rather than implying audio exists.
