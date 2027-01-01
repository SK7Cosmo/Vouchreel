# Vouchreel GUI-05 — Render / Export Workspace Reconnaissance

**Status:** Reconnaissance complete — awaiting product-owner approval. No production code, tests, fixtures or frontend assets were created or modified for this document.
**Milestone:** GUI-05 (Render / Export)
**Date:** 2026-12-31
**Baseline:** `main` at `c0e3a48` ("Added QA Checklst")
**Companion documents:** `docs/milestones/GUI-02_WORKSPACE_ARCHITECTURE_RECONNAISSANCE.md` (§9, §11.6, §15, §17, §18), `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` (§7, §12–§13), `docs/architecture.md`, `README.md`, `docs/milestones/GUI-03_Presentation_Editor_IMPLEMENTATION_REPORT.md`.

**Evidence notation used below**

- `[Verified]` — read directly in the repository at the cited path.
- `[Proposed]` — design recommendation for approval; not implemented.
- `[Blocked]` — a capability does not exist today and cannot be exposed without new backend work.
- `[Existing]` / `[Adaptable]` / `[Ext. required]` / `[New feature]` — capability classifications used in the backend inventory (§2).

**Lifecycle invariant (must be preserved):** `Edit -> Save -> Verify -> Record -> Render -> Export`. Rendering is a separate operation: it must not start, stop or modify a Recording Studio session, must not run or require verification, and must not silently merge verification, narration or recording into the render job. Verification, recording and rendering remain distinct jobs/surfaces. The only writes a render performs are the fresh run directory described below and the existing engine's managed-narration `plan.json` side effect (§1.4).

---

## Executive Summary

**What already exists [Verified].** The render engine is mature and CLI-first:

- `vouchreel.cli.render_project(project, output, capture_provider, renderer, write_resolved_project)` runs the complete pipeline (`preflight -> capture -> FFmpeg render -> validate_output`) into an empty caller-supplied output directory and returns the evidence dictionary (`vouchreel/cli.py:86-140`).
- `vouchreel render` wraps it: it resolves optional provider/renderer import specs, passes `write_resolved_project=True`, writes `report.json`, and prints the evidence (`vouchreel/cli.py:323-369`).
- The default capture (`PlaywrightCapture._capture_render`, `vouchreel/browser.py:885-928`) records the browser into `raw/`, writes `events.jsonl`, optional per-step `keyframes/step-NN.png`, and a best-effort `failure.png` on capture failure.
- The renderer (`FFmpegRenderer.render`, `vouchreel/render.py:792-988`) and validator (`validate_output`, `vouchreel/render.py:991-1007`) produce and verify a fixed-profile MP4.
- Preflight foundations exist: `doctor.run_checks` returns structured `Diagnostic(status, name, message, remediation)` records (`vouchreel/doctor.py:37-41, 836-844`), and managed narration has a read-only integrity preflight (`preflight_managed_narration`, `vouchreel/narration_alignment.py:559-633`) plus approval state (`check_approval`, `vouchreel/narration_script.py:942+`).
- The GUI already has the right service pattern to copy: `vouchreel/app/verification.py` wraps `cli.verify_project` in a worker thread, allocates fresh run directories under the project folder, uses `JobManager`, refuses concurrent runs, and serves a verbatim read model. The Verification UI (`frontend/src/screens/VerificationEditor.tsx`) demonstrates poll/reattach/error-state handling.
- The `export` workspace section already exists in `frontend/src/screens/Workspace.tsx:100-109`, disabled and routed to the generic `Upcoming` panel.

**What does not exist today [Verified].**

- No render app service, render routes, run directory allocator, render run manifest/read model or render job.
- No artifact/media endpoint; the local API is JSON-only (`vouchreel/app/api.py:91-121, 153-235`), static serving only exposes the bundled frontend under its static directory, and there is no `HEAD`/HTTP Range support (`api.py:60-121, 312-370`).
- No open-folder route (B7).
- No preflight API route, no stage callbacks in `FFmpegRenderer.render`, no FFmpeg progress, and no cancellation mechanism (`render.run_ffmpeg` uses `subprocess.run`, `vouchreel/render.py:94-103`).
- No recording-status or verification-status dependency for render; render always performs its own fresh capture.
- No Export Workspace UI, types, API methods, pure-logic checks or CSS.

**What must be built [Proposed].** A thin `RenderService` over `cli.render_project` (mirroring `VerificationService`), a run manifest and read model for the latest run, a read-only preflight route (doctor render checks + managed narration state), a typed project-scoped artifact endpoint with authenticated fetch-to-blob preview, an explicit open-folder route, optional additive stage instrumentation for a truthful 5-stage ladder (otherwise an honest 4-stage ladder), and the Export Workspace screen with preflight checklist, stage ladder, capture step `N/M`, video preview, output facts, failure presentation and artifact list. Enable the `export` section and keep all CLI behavior unchanged.

**Recommended slices (summary; full plan in §10).**

1. **GUI-05.1 — Render job, fresh run directories, manifest and read model** (backend + service tests; no real browser/FFmpeg in tests).
2. **GUI-05.2 — Preflight, typed artifacts and open-folder** (backend routes + security tests).
3. **GUI-05.3 — Truthful stage/capture progress instrumentation** (optional additive `FFmpegRenderer` stage hook; event-log step tailer; live status read model; fallback if the hook is declined).
4. **GUI-05.4 — Export Workspace UI and enabled section** (ExportEditor, helpers, styles, API wiring, Node checks, build, packaged Windows playback check).

**Genuine blockers to approve/account for.**

1. **No artifact/media serving capability (B2).** Blocks in-app video preview, failure image and log/artifact viewing. CSP already allows `'self'` and `blob:` for media/images; the API needs a binary/streaming response path.
2. **No render job/run service or read model.** Blocks tracked rendering and preview of any run.
3. **No open-folder route (B7).** Blocks the post-render "Open folder" action.
4. **No true Compose/Encode separation or cancellation in the renderer.** Compose vs Encode stages require a small additive engine hook (or collapse to a single truthful "Render" stage); cancellation is genuinely unsupported and must not be offered.
5. **Packaged WebView2 H.264/AAC playback is unverified.** In-app preview acceptance depends on it; verify early on a packaged build. `Open folder` remains available as a truthful fallback for external playback.
6. **Render output profile is fixed** at 1920x1080, 30 fps, H.264/AAC MP4. Format/resolution/quality choices are unsupported and must not be shown.

---

## 1. Architecture Assessment

### 1.1 Current render pipeline [Verified]

```
vouchreel render <project.yaml> --output <empty-dir>
  -> load_project()                                   (config.py; validates YAML, resolves paths)
  -> cli.render_project()
       1. resolve output dir, mkdir, require empty   (cli.py:108-112)
       2. managed narration preflight if script.yaml exists
          -> narration_alignment.preflight_managed_narration()
             (approval, script mapping, manifest/audio hashes, duration; read-only)   (cli.py:114-121)
       3. write resolved-project.json (only when write_resolved_project=True)       (cli.py:123-125)
       4. capture_provider.capture(project, output)   default PlaywrightCapture()   (cli.py:127-132)
       5. renderer.render(project, captured, output)  default FFmpegRenderer()      (cli.py:129-133)
       6. validate_output(path)                                                     (cli.py:134)
       7. add steps_passed, assertions_passed, and visual-report summary/warnings/notes
          to the evidence dict                                                       (cli.py:135-140)
  -> CLI writes report.json from evidence and echoes it                              (cli.py:366)
```

`render_project` accepts an already-loaded `Project` or a YAML `Path` (`cli.py:105-107`). The GUI job must pass the saved project **file path** so the worker reloads the saved document and never runs unsaved editor drafts (same guarantee as `VerificationService`, `vouchreel/app/verification.py:230-236`).

### 1.2 Captured artifacts [Verified]

`PlaywrightCapture._capture_render` (`browser.py:885-928`):

- creates `keyframes/` and `events.jsonl` under the run directory;
- records browser video via `record_video_dir=str(directory / "raw")` (`browser.py:889-897`);
- emits `capture_meta`, `navigation`, `step_started`, `step_passed`, `step_failed`, `capture_complete` events with a step index (`browser.py:912-921`);
- writes `keyframes/step-NN.png` only for steps with `keyframe: true` (`browser.py:914-915`);
- on a capture exception emits `step_failed` with a bounded/sanitized error and attempts `failure.png` (`browser.py:919-923`);
- returns `CaptureResult(footage, events, duration)` where `footage` is the Playwright recording path.

The rendering path has no interaction with `vouchreel/recording.py`, `RecordingSession`, or the `recordings/` directory. Render is a fresh browser run.

### 1.3 Renderer stages and fixed output profile [Verified]

`FFmpegRenderer.render` (`render.py:792-988`):

1. `scenes_from(capture)` + `hold_scenes(...)`; computes body length, story end and fade.
2. Managed narration plan if `is_managed_project(project)` is true: `build_managed_plan(...)`, `write_plan(plan, plan_path(...))`, raise `NarrationError` if `blocking_errors`; otherwise legacy `plan_render_audio(...)`.
3. `export_subtitles(...)` -> `captions.ass` and `walkthrough.srt`.
4. `make_card(...)` -> `opening.png` / `closing.png`.
5. FFmpeg encodes `opening.mp4`, `closing.mp4`, `body.mp4`.
6. `segments.txt` + concat -> silent `walkthrough.mp4`.
7. `mux_audio(...)` when audio cues exist; writes `visual-report.json` (summary, warnings, notes).
8. `validate_output(path)` (in `render_project`) runs an FFmpeg decode check (`validation.log`) and requires `1920x1080`, `30 fps`; if an audio stream exists it must be AAC.

Fixed constants and encoding (`render.py:41, 697`; `camera.py:18`):

- Canvas: `WIDTH, HEIGHT = 1920, 1080`.
- Frame rate: `FPS = 30` (imported from `camera`, reused by `ENCODE` and zoompan).
- Video: `libx264`, `-preset veryfast`, `-crf 18`, `-pix_fmt yuv420p`, `-r 30`, no audio (`-an` for silent segments).
- Audio (when present): AAC.
- Container: MP4.
- The only user-configurable, engine-supported inputs are project fields (viewport size, cards, captions, effects, narration audio/cues, visual report) — not output format, codec, resolution, bitrate or frame rate.

**Consequence [Blocked].** GUI-05 must not offer format/resolution/quality/fps selectors, "export to GIF/WebM", or a "resolution" dropdown. The Output Facts card should state the validated fixed facts from `validate_output` instead.

**Managed-narration side effect [Verified].** Rendering a managed-narration project writes `narration/plan.json` via `write_plan` inside `FFmpegRenderer.render` (`render.py` line 838). This is existing renderer behavior shared with the CLI; GUI-05 should not suppress it, but it must not be described as "render is completely read-only" and must not touch `script.yaml`, approval files or recordings.

### 1.4 Evidence and validation facts [Verified]

`validate_output(path)` returns (`render.py:991-1007`):

```json
{
  "path": "<absolute path to walkthrough.mp4>",
  "duration_seconds": 42.3,
  "resolution": [1920, 1080],
  "fps": 30,
  "decode": "passed",
  "audio": { "codec": "aac", "decode": "passed" },
  "bytes": 12345678
}
```

`audio` is present only when an audio stream exists. `render_project` adds:

- `steps_passed` — count of `step_passed` events in the capture;
- `assertions_passed` — count of `assertion_passed` events;
- `visual` — `{...visual-report summary, warnings, notes, report: "visual-report.json"}`.

`report.json` is written by the CLI command only, not by `render_project` (`cli.py:366`). A GUI runner that uses `render_project` directly would not create `report.json` unless it mirrors the CLI write; the proposed default runner does this for CLI parity.

### 1.5 Artifact inventory per run [Verified]

| File in run directory | Producer | When present | Proposed GUI use |
|---|---|---|---|
| `walkthrough.mp4` | FFmpegRenderer concat+mux | Successful render | Video preview (typed artifact `video`) + facts |
| `walkthrough.srt` | `export_subtitles` | Always during render | Side artifact (`subtitles`), view |
| `captions.ass` | `export_subtitles` | Always during render | Internal; optional side artifact |
| `opening.png`, `closing.png`, `opening.mp4`, `closing.mp4`, `body.mp4`, `segments.txt` | FFmpegRenderer | Render stages | Internal; not primary UI artifacts |
| `visual-report.json` | FFmpegRenderer | Successful render (before validation) | Parsed into read model (`visual`), artifact `visual-report` |
| `events.jsonl` | PlaywrightCapture | Capture started | Capture step progress, artifact `events` |
| `keyframes/step-NN.png` | PlaywrightCapture | Steps with `keyframe: true` | Optional side artifacts (`keyframe-NN`) |
| `failure.png` | PlaywrightCapture | Capture failure only (best effort) | Failure panel image (`failure`) |
| `raw/<recording>` | PlaywrightCapture | Capture ran | Not exposed by default (source recording) |
| `ffmpeg.log` | `run_ffmpeg` | Any FFmpeg invocation | Failure/diagnostics artifact (`ffmpeg-log`) |
| `validation.log` | `validate_output` | Validation attempted | Failure/diagnostics artifact (`validation-log`) |
| `report.json` | CLI render command / proposed GUI runner | Successful pipeline | Read model source + artifact `report` |
| `resolved-project.json` | `render_project(..., write_resolved_project=True)` | CLI/parity runs | Not exposed (snapshot; optional debug) |
| `render-run.json` (proposed) | RenderService | Terminal success/failure | Run manifest for read model/staleness |

**Failure reality [Verified].** `failure.png` exists only for a capture failure. An FFmpeg/encoding/validation failure may leave partial files (`opening.mp4`, `body.mp4`, partial `walkthrough.mp4`, logs) but no `report.json` and no validated `walkthrough.mp4`. The UI must not treat "file exists" as success; success is defined by the render pipeline returning evidence and the run manifest recording `succeeded`.

### 1.6 Progress, stages, cancellation [Verified]

| Signal | Availability | Evidence |
|---|---|---|
| Capture step `N` of `M` | **Available** by tailing `events.jsonl`; total from saved project step count at run start; `step_started`/`step_passed`/`step_failed`/`capture_complete` | `browser.py:912-921` |
| Capture currently launching | Before `events.jsonl` has usable events | Run dir exists, events absent/empty |
| Preflight stage | Before capture starts; managed narration preflight raises early | `cli.py:114-121` |
| Compose vs Encode boundary | **Not exposed**; code-boundary only inside `FFmpegRenderer.render` | `render.py:792-988` |
| FFmpeg progress percentage | **Not available**; `run_ffmpeg` uses `subprocess.run` and captures stderr into return/log | `render.py:94-103` |
| Validation stage | Runs after renderer returns, before `render_project` returns | `cli.py:133-134` |
| Cancellation | **Not available**; no Playwright cancel hook, no Popen/process control, no cancel route | `api.py:153-235`, `jobs.py` has cooperative model only |
| Job persistence across app restart | **Not available**; `JobManager` is in-memory | `vouchreel/app/jobs.py` |

**Consequence [Proposed].** The Export Workspace may show a stage ladder (`Preflight -> Capture -> Compose -> Encode -> Validate`) only if stages are genuinely emitted. Two truthful options:

- **Option A (recommended):** add an optional, backward-compatible `on_stage` callback to `FFmpegRenderer` (`FFmpegRenderer(on_stage=None)`), emitting `compose` at renderer start and `encode` before the first `run_ffmpeg` call. A thin GUI wrapper marks `preflight`, `capture` and `validate`. Default CLI behavior is unchanged when no callback is supplied.
- **Option B (no engine change):** display a 4-stage ladder `Preflight -> Capture -> Render -> Validate`, with "Render" covering compose+encode. This is honest and requires no engine edit, but loses the Compose/Encode split specified in the GUI-02 design.

In both options the UI must never render a 0–100% bar, never interpolate progress from elapsed time, and never show a Cancel button.

### 1.7 Architectural assessment

- **Strong engine foundation, missing application boundary.** The hard parts (browser capture, composition, audio alignment, validation) exist and are tested. GUI-05 is dominated by application-boundary work: service, job, read model, preflight route, artifact serving, UI.
- **`VerificationService` is the right blueprint.** It wraps a CLI entry point lazily (`..cli` imported only in `_default_runner` to keep GUI startup light), runs on a daemon worker thread, refuses concurrent runs, allocates an empty unique run directory under `<project>/output/verification/run-<stamp>-<hex>`, and returns a read model with `available`, relative paths and staleness (`verification.py:52-60, 82-135, 167-254`). Render should mirror this under `output/render/` with the additional manifest and artifact needs.
- **No platform dependency should be added.** The render path, artifact serving, blob preview and open-folder action all use Python stdlib, existing React/Vite tooling and existing engine modules. No new Python or npm dependencies are proposed.
- **Security model must extend, not weaken.** `api.py` binds loopback only, requires the per-launch bearer token on every `/api` request, validates Host/Origin, never uses wildcard CORS, and keeps the CSP restrictive (`api.py:1-9, 127-147, 361-365`). Artifact and open-folder routes must follow the same rules with typed, project-contained allow-lists; media playback must use the bearer token via `fetch` + object URL rather than a token in a URL or a widened CSP.

---

## 2. Backend Capability Inventory

Legend: **Existing** = callable today and sufficient; **Adaptable** = thin app service/route wrapper needed; **Ext. required** = new backend capability needed; **New feature** = does not exist at all; **Blocked** = unavailable and must not be faked.

| Capability | Class | Entry point / evidence | GUI-05 notes |
|---|---|---|---|
| Execute render pipeline | **Adaptable** (long job) | `vouchreel.cli.render_project` (`cli.py:86-140`) | Thin RenderService worker wrapper; must run in worker thread, never HTTP thread |
| Fresh empty run directory | **Ext. required** (app layer; mirror GUI-04 pattern) | `VerificationService._allocate_run_dir` (`app/verification.py:199-228`) | New `output/render/run-<stamp>-<hex>/` allocator; never reuse a non-empty dir; `render_project` itself enforces emptiness (`cli.py:111-112`) |
| Render job lifecycle | **Ext. required** (shared B3 pattern exists for verification) | `JobManager` (`app/jobs.py`), `VerificationService.start_run` (`app/verification.py:167-254`) | Job kind `render`, `cancellable=False`, worker thread, concurrent render refused |
| Render job routes | **Ext. required** | `GET /api/jobs`, `GET /api/jobs/<id>` exist (`api.py:163-167`); no create route for render | Add `POST /api/projects/render/run`, `GET /api/projects/render` |
| Render run read model | **Ext. required** | No render read model; `VerificationService.latest` is the pattern (`app/verification.py:82-161`) | New latest-run scan, manifest parsing, output facts mapping, artifact availability, staleness |
| Render run manifest / outcome | **Ext. required** | Nothing persists job outcome/timestamp/project hash | Proposed GUI-owned `render-run.json` written at terminal state; `report.json` written on success for CLI parity |
| Programmatic validation facts | **Existing** | `validate_output` (`render.py:991-1007`), `render_project` evidence (`cli.py:134-140`) | Copy values into read model; do not recompute in UI |
| Capture step progress | **Adaptable** | `events.jsonl` events (`browser.py:912-921`) | Tail/parse events for active job; no percentage |
| Compose/Encode stage markers | **Ext. required** (small additive engine hook) | `FFmpegRenderer.render` has no hook (`render.py:792-988`) | Optional `FFmpegRenderer(on_stage=None)`; fallback is 4-stage `Render` ladder |
| Validate stage marker | **Adaptable** (wrapper timing) | Validation runs immediately after renderer returns (`cli.py:133-134`) | Wrapper can mark Validate active at renderer return; completion when job succeeds |
| FFmpeg percentage | **Blocked** | `run_ffmpeg` uses `subprocess.run` (`render.py:94-103`) | Not available; do not expose a bar |
| Cancellation | **Blocked** | No engine hook, no cancel route; `jobs.py` cooperative model only | Do not offer Cancel; `cancellable=False`; document background/no-cancel honestly |
| Preflight diagnostics | **Adaptable** | `doctor.run_checks` -> `Diagnostic(status, name, message, remediation)` (`doctor.py:37-41, 836-844`) | New read-only preflight route; run in request thread (serialized) or injectable runner; no writes |
| Managed narration approval/preflight | **Existing** (functions) / **Adaptable** (route) | `is_managed_project`, `preflight_managed_narration` (`narration_alignment.py:559-633, 774-781`); `load_script`, `check_approval`, `script_mapping_errors` (`narration_script.py`) | Read-only; expose approval state/reasons and preflight pass/fail; render still enforces it |
| Background audio presence | **Existing** (partial) | `audio.background` in `Project` (`config.py:143-145`); `plan_render_audio` warns on probe errors (`render.py:725-768`) | Not a doctor check; do not fabricate a preflight failure; render warnings surface via `visual-report.json` |
| Artifact/media serving | **Ext. required** (shared B2; never built) | `api.py` is JSON-only; CSP allows `img-src 'self' data: blob:` and `media-src 'self' blob:` (`api.py:361-365`) | Typed `runId` + allow-list artifact route; binary streaming response path; auth stays bearer header |
| HTTP Range / HEAD for video | **Ext. required** (or avoid relying on it with blob playback) | `_Handler` has GET/POST/PUT/DELETE/OPTIONS only; no Range handling (`api.py:60-121`) | Add single-range + HEAD support for correctness; frontend still uses authenticated fetch->Blob |
| Open folder in Explorer (B7) | **Ext. required** | No route or helper in `app/`; only `webbrowser.open` in `app/__main__.py` | Explicit user action route using project-resolved run directory; injectable opener for tests |
| Copy path | **Existing** (frontend pattern) | `Workspace.tsx` Overview copy-path (`navigator.clipboard`) | Reuse for run path (project-relative) if desired |
| Staleness detection | **Existing** primitive | `_project_hash(project)` (`verification.py`) | Compute at run start; store in manifest; compare in read model |
| Project session / saved-document execution | **Existing** | `ProjectService.current()` (`app/projects.py`); `render_project(Path)` reloads | Worker captures saved `session.path`; never runs unsaved drafts |
| Auth / host / origin / CSP baseline | **Existing** | `api.py` security model (`api.py:1-9, 127-147, 312-370`) | Reuse unchanged; no wildcard CORS; keep CSP; artifact route still under `/api` auth |
| GUI app wiring | **Adaptable** | `Application` (`app/runtime.py:18-96`); injectable `verification_runner` pattern | Add `RenderService` + injectable render/preflight/open-folder callables |
| Error translation | **Existing** | `AppError` hierarchy (`app/errors.py`) | New safe codes for render/preflight/artifact/open-folder; no tracebacks, paths or secrets in messages |
| Recording availability / status introspection | **Blocked / out of scope** | No read model exists; render code path does not call `recording.py` | Do not invent a recording badge; render always captures fresh. Static UI copy states this; a recording-status API would be separate scope |
| Verification report integration | **Blocked / out of scope** | `render_project` does not read or produce `verification-report.json` | Render must not require or run verification; do not show verification results as render preflight |
| Output format/resolution/quality options | **Blocked** | `ENCODE` and `validate_output` fixed (`render.py:41, 697, 991-1007`) | Do not expose selectors; display fixed validated profile |
| Render history list/browser | **New feature** (deferred) | None exists; only latest-run discovery needed | Show latest run only (decision D7 in GUI-02 recon); no history browser in GUI-05 |
| CLI preservation | **Existing** | CLI commands untouched by this proposal except optional renderer callback default (`None`) | CLI output/behavior identical when callback unused |

---

## 3. Frontend Gaps and Current State

### 3.1 What exists in the frontend [Verified]

- `Workspace.tsx` defines the seven sections. `export` is `enabled: false`, label "Export Workspace", eyebrow "Ship", icon `export`, description "Render the finished video, follow progress and review the validation report." (`frontend/src/screens/Workspace.tsx:100-109`). Because it is disabled, `Workspace` renders the generic `Upcoming` panel ("Not available in GUI-1", lock chip) for `export` (`Workspace.tsx:252, 418-443`).
- App navigation renders disabled sections with a lock (`App.tsx:251-270`). Dirty guard currently tracks workflow + presentation dirty state only; sections swap by conditional render (`App.tsx:31-50, 85-105`). Leaving a dirty Workflow/Presentation editor triggers the discard confirmation before entering Export, which means an unsaved draft is discarded by explicit confirmation and Export always renders the saved file.
- `api.ts` wraps every request with the bearer token and JSON parsing/error normalization (`frontend/src/api.ts:53-104`). It has no blob/binary helper and no render/preflight/artifact/open-folder methods (`api.ts:106-173`).
- `types.ts` has no render types. `JobSummary` (`types.ts:278-286`) omits fields the backend already returns (`createdAt`, `startedAt`, `finishedAt`, `cancellable`, `cancelRequested` in `app/jobs.py` Job.to_dict).
- `VerificationEditor.tsx` is the reusable UI pattern: load latest + jobs on mount, find active job and reattach, poll `api.job(id)` every 1500 ms until terminal, stop on success/failure, catch transient poll errors, show banner (including "Runs cannot be cancelled mid-flight"), retry/refresh, and load-error/empty states (`VerificationEditor.tsx:80-291`).
- Pure presentation helpers live in `frontend/src/screens/verificationPresentation.ts` with a Node check script `frontend/scripts/verificationPresentation.checks.ts` compiled by `check-verification-presentation.mjs` (`frontend/package.json` scripts). This is the established way to test UI logic without adding a browser test framework.
- Design system tokens and classes exist (`frontend/src/styles.css`): `--bg/--panel/--accent/--amber/--danger/--sky/--violet`, `.chip`, `.card`, `.pipeline`/`.pipeline-5` stage styles, `.verif-*` status/banner styles, `.upcoming-panel`, `.editor-action-bar`, responsive rules. Icons available include `export`, `play`, `folder`, `file`, `terminal`, `refresh`, `alert`, `check`, `clock`, `copy`, `shield` (`frontend/src/icons.tsx`).
- No browser/UI test harness exists (limitation L-01). Frontend checks are pure TypeScript modules only.

### 3.2 Gaps to close [Verified]

1. **Section disabled.** `export` has no component, only `Upcoming`.
2. **No API contract.** Missing fetch functions for latest render/preflight/artifacts/open-folder; missing blob/text artifact fetch with `Authorization` header; missing TypeScript types for render read model, preflight, progress, artifacts.
3. **No media handling.** No authenticated fetch-to-blob helper, no object URL lifecycle/cleanup, no `<video>`/`<img>` error or loading states, no handling for large files or unsupported codecs. CSP already permits `blob:` for `img-src` and `media-src`, so the existing CSP does not need widening.
4. **No truthful progress UI.** No stage ladder, no capture `N/M` display, no live status refresh; `JobSummary.progress` must not be presented as a render percentage.
5. **No preflight UI.** No rendering of `Diagnostic` status/name/message/remediation, blocking vs advisory distinction, narration approval state, or refresh/recheck.
6. **No output/failure presentation.** No Output Facts card, warnings/notes, artifact list, stale-run badge, failure panel (`failure.png`, `ffmpeg.log`, `validation.log`), or safe error banner.
7. **No open-folder/copy-path action for runs.** Copy path exists only for the project folder in Overview.
8. **No pure helpers/checks.** No `renderPresentation.ts`, no Node check script, no `check:render-presentation` npm script.
9. **Existing type drift.** `JobSummary` lacks timestamp/cancel metadata needed if the UI shows job timing or uses `cancellable`; update type only if needed for render.
10. **Stale generic Upcoming copy (L-08).** `Upcoming` still says "Not available in GUI-1"; enabling `export` removes it for this section, but disabled sections `recording`/`narration` remain stale (out of GUI-05 scope; do not silently rewrite unrelated sections).

### 3.3 Recording availability/status [Verified finding]

There is no backend or frontend model for recording-session availability/status, and the render pipeline does not consult stored recordings. Render always launches its own Playwright capture into the new run directory. GUI-05 must therefore not display a "Recording ready" or "Last recording" status, and must not gate rendering on Recording Studio or verification. The Export Workspace should instead carry explicit static copy that rendering performs a fresh browser capture of the saved workflow and does not reuse a recorded session or verification run. A recording-status read model would be new scope (GUI-07).

---

## 4. Proposed Screens and Components

### 4.1 Visual hierarchy [Proposed]

```
+----------------------------------------------------------------------------------------+
| EXPORT WORKSPACE / Render & export   [Render] [Refresh]  run: output/render/run-2026...|
+----------------------------------------------------------------------------------------+
| PREFLIGHT  (Ready / 1 blocking issue / checking...)              [Recheck]  checked 12:00|
|  PASS    FFmpeg       ...                                                              |
|  WARN    Font         ... remediation ...                                              |
|  FAIL    Browser      ... remediation ...                                              |
|  INFO    Managed narration: not_approved -> reasons (only when script.yaml exists)     |
+--------------------------------------------+-------------------------------------------+
|  VIDEO PREVIEW (walkthrough.mp4)           |  STAGES                                   |
|  +--------------------------------------+  |  01 Preflight  done                      |
|  |                                      |  |  02 Capture    running - Step 4 / 12    |
|  |         <video controls>             |  |  03 Compose    pending                   |
|  |                                      |  |  04 Encode     pending                   |
|  |                                      |  |  05 Validate   pending                   |
|  +--------------------------------------+  |                                           |
|  No preview until a validated render exists|  OUTPUT  walkthrough.mp4                  |
|                                            |  00:42.3  x  1920x1080  x  30 fps  x 12.4 MB|
|                                            |  decode passed  x  audio AAC passed       |
|                                            |  steps 12  x  assertions 10               |
|                                            |  [Matches saved project / Stale render]   |
+--------------------------------------------+-------------------------------------------+
| WARNINGS / NOTES (from visual-report.json verbatim)                                    |
| ARTIFACTS  walkthrough.mp4 | walkthrough.srt | events.jsonl | report.json | ...          |
| [Open folder]  [Copy run path]                                                         |
+----------------------------------------------------------------------------------------+
```

When there is no run yet, the preview/facts/artifacts area is replaced by an honest empty state (`No render yet` + explanation of fresh run folder and non-discovery of CLI outputs elsewhere). When a job is active, a banner states that rendering continues in the background if the user leaves the section and that it cannot be cancelled; the stage ladder and progress come from the server read model. When a render failed, the preview is replaced by a failure panel (safe message, `failure.png` if present, available logs); no video player or success facts are shown.

### 4.2 Component breakdown [Proposed]

| Component / module | Responsibility |
|---|---|
| `Workspace.tsx` (edit) | Set `export.enabled = true`; render `<ExportEditor projectName={project.name} projectStepCount={project.stepCount} />` for `export`; keep section id/label/icon. Remove reliance on `Upcoming` for this section only. |
| `frontend/src/screens/ExportEditor.tsx` (new) | Container: loads latest render + preflight; reattaches active render job; polls while active; manages video/failure-image blob URLs and artifact fetches; renders header, preflight, stage ladder, preview/failure panel, output facts, warnings, artifacts, open-folder/copy actions, banners, empty/loading/error states. |
| `PreflightPanel` (inside ExportEditor or own file) | Renders each diagnostic's status/name/message/remediation verbatim; shows blocking vs advisory counts and managed narration state/reasons; loading/error/recheck; explains render does not require verification/recording (static copy); disables Render only when a loaded preflight has blocking failures. |
| `StageLadder` | Ordered stage list with states pending/active/done/failed; capture `Step N of M` (or "Launching browser"; never a bar); handles 4-stage fallback (`Render` instead of Compose+Encode) if callback not approved. |
| `RenderPreview` | Video player bound to blob URL on succeeded run; loading/error; failure panel with optional `failure.png` blob image and logs; empty state; no autoplay; 16:9 frame. |
| `OutputFactsCard` | Displays server-supplied `output` facts (filename, duration, resolution, fps, decode, bytes, audio, steps/assertions passed), visual warnings/notes, and stale/match indicator. No client-side recomputation of validation facts; only formatting helpers. |
| `ArtifactList` | Lists server-supplied allow-listed artifacts with availability, kind label, size; opens text/log/report artifacts via authenticated fetch in a read-only viewer (`<pre>`/dialog) or leaves them as listed; video is previewed above; keyframe thumbnails optional if present. |
| `RenderActions` | `Render` / `Render again` (disabled while active or preflight blocking), `Refresh`, `Recheck preflight`, `Open folder`, `Copy run path`. No Cancel, no format/resolution controls, no "Run verification" shortcut. |
| `frontend/src/screens/renderPresentation.ts` (new) | Pure helpers: diagnostic status labels/classes (`PASS`/`WARNING`/`FAIL`/`INFO`), blocking/warning summaries, format bytes/duration, stage state labels/ordering, artifact labels, preflight readiness decision, job-progress copy. No invented values; only formats/copies server fields. |
| `frontend/scripts/renderPresentation.checks.ts` + `check-render-presentation.mjs` (new) | Node pure-logic checks compiled with the existing TypeScript compiler (same pattern as `check-verification-presentation.mjs`); add `check:render-presentation` to `frontend/package.json`. |
| `frontend/src/api.ts` (edit) | Add `render()`, `runRender()`, `renderPreflight()`, `openRenderFolder(runId)`, `fetchArtifactBlob(runId, key)`, `fetchArtifactText(runId, key)`; reuse token/base/error handling; artifact fetches send `Authorization` and return `Blob`/text without JSON parsing. |
| `frontend/src/types.ts` (edit) | Add `RenderLatest`, `RenderRun`, `RenderOutputFacts`, `RenderArtifact`, `RenderProgress`, `RenderStage`, `RenderPreflight`, `RenderDiagnostic`, `RenderNarrationPreflight`; optionally extend `JobSummary` with `createdAt`/`startedAt`/`finishedAt`/`cancellable`/`cancelRequested` to match backend (all optional or required consistent with backend). |
| `frontend/src/styles.css` (edit) | Add `.export-*`/`.render-*` styles for header, preflight list, stage ladder, 16:9 preview, facts grid, artifact rows, failure/log viewer; reuse tokens and responsive rules down to 760px. |

### 4.3 Visual identity and honesty rules [Proposed]

- **Hero:** the video preview player plus the stage ladder; before a successful render the hero is the preflight + stage state, not a fake player.
- **Status colors:** reuse existing palette grammar — success/`PASS`/done `--accent`, warning `--amber`, failure/`FAIL` `--danger`, info/running `--sky`, neutral/observed `--violet` where needed, muted `--dim` for unavailable/pending. Do not introduce new semantic colors.
- **No fabricated visuals:** no progress bar/percentage, no estimated time remaining, no waveform, no fake frames/posters/thumbnails, no fake log lines, no placeholder output facts, no Cancel button, no format/resolution dropdowns, no "recording" badge.
- **Truthful empty/failure states:** missing `failure.png` is shown as absent rather than a broken image; logs are shown only if artifact availability is true; partial files after failure are never called a valid video; an older render is labelled stale when the project hash differs.
- **Accessibility:** `<video controls>` with accessible label; stage ladder items use text status (not color alone); banners use `role="status"`/`role="alert"` as in Verification; focusable buttons; remediation text selectable; keyboard reachable actions.
- **Responsive:** desktop grid (preview + facts/stages side by side) collapses to a single column at narrow widths; stage ladder wraps; buttons stack; long artifact/log names wrap or truncate with title; no horizontal overflow from 1480px down to ~760px.

---

## 5. User Flows

### 5.1 Primary journey — successful render [Proposed]

1. Open a saved project; navigate to **Export Workspace** (enabled).
2. On mount, the UI requests `GET /api/projects/render` and `GET /api/projects/render/preflight` in parallel.
   - Latest render read model returns `available: false` (no run) or the latest run.
   - Preflight returns doctor render checks (FFmpeg, Browser, Font) and managed narration state.
3. User reads preflight: blocking failures are visually distinct and include remediation; warnings are advisory; managed narration status is shown when `script.yaml` exists; static note explains render captures fresh and does not require a verification report or recording.
4. User clicks **Render**. `POST /api/projects/render/run` returns a pending job; the UI shows the active banner and starts polling the render read model/status (~1.5s).
5. Worker thread:
   - marks job running; allocates fresh `output/render/run-<stamp>-<hex>/`;
   - runs render preflight (managed narration) and marks Preflight done/active;
   - starts capture; events tail yields `Step N of M` (from real `events.jsonl`);
   - engine emits Compose/Encode (if Option A hook approved; otherwise a single Render stage);
   - Validate runs; on success the runner writes `report.json`, service writes terminal `render-run.json` manifest with success and project hash; job succeeds.
6. UI sees succeeded job and refreshes the read model: success banner, stage ladder all done, Output Facts from the manifest/evidence, warnings/notes verbatim, artifact list.
7. UI fetches the video artifact with the bearer token into a Blob and sets an object URL on `<video controls>`; user plays preview.
8. User clicks **Open folder** (explicit action) -> `POST /api/projects/render/open-folder` opens the run folder in Explorer; or copies the project-relative run path. Side artifacts can be inspected.

### 5.2 Render failure — capture, narration or FFmpeg/validation [Proposed]

1. User starts render; job runs.
2. Failure can occur at:
   - **Managed narration preflight:** `preflight_managed_narration` raises before capture; no browser runs; run dir exists empty/partial; job fails with safe message; failure artifacts absent.
   - **Capture failure:** Playwright raises; `step_failed` + `failure.png` (best effort); no renderer output; manifest records failed; UI shows failure panel with message, `failure.png` if available, `events` artifact available.
   - **Render/FFmpeg failure:** logs (`ffmpeg.log`) and possibly partial intermediate files; no `report.json`; manifest records failed; UI shows message + log artifact viewer; no player.
   - **Validation failure:** `validation.log` present; `walkthrough.mp4` may exist but is not valid; manifest records failed; UI must not present it as successful preview.
3. Job terminal state is `failed`; banner shows safe error message; no success facts/player; rerun allocates a new fresh run directory (the failed dir is never reused).

### 5.3 Concurrent/duplicate start and navigation/reattach [Proposed]

- While a render job is pending/running, the Render button is disabled; a second `POST` returns 409 `render_already_running`.
- Leaving Export unmounts the UI but does not stop the job. Returning loads the active job/progress from `GET /api/projects/render` and resumes polling. A previously rendered run remains visible until a new run supersedes it; while a new run is active the UI shows active progress/status (and keeps the previous run accessible unless the active run succeeds? Proposed: display active run state; once terminal, show that run as latest).
- No Cancel control is shown; active banner states rendering continues in the background and cannot be cancelled.
- If the app is closed/restarted mid-run, the worker thread dies with the process; no job is reattached; incomplete run folders without a terminal manifest are never presented as successful. The latest completed run remains discoverable on disk.

### 5.4 Stale render flow [Proposed]

1. Render succeeds for project hash `H1`; Output Facts show "Matches saved project".
2. User edits/saves workflow or presentation -> saved project hash `H2`.
3. Returning to Export loads the latest run whose `projectSha256 = H1`; read model returns `matchesCurrentProject: false`; UI shows a stale warning ("This render was produced from an earlier version of the project"), while still allowing playback of that historical file.
4. Rendering again creates a fresh run directory with `H2`; on success it becomes the latest run and matches.

### 5.5 Preflight recheck flow [Proposed]

1. Open Export with a deliberate blocker (e.g., missing FFmpeg/browser or unapproved managed narration).
2. Preflight lists the FAIL item with remediation; Render is disabled.
3. Fix the environment/project in the appropriate surface; click **Recheck** (or leave and re-enter Export).
4. New preflight reflects current state; if no blockers remain, Render enables. Preflight never performs installation or repairs.

### 5.6 Separation flow (no prior verification/recording) [Proposed]

1. Project has never been verified and has no Recording Studio session.
2. Export shows no verification state and no recording state; static copy states rendering runs a fresh browser capture of the saved workflow.
3. Render succeeds using only `render_project`; no verification report and no recording files are produced; no `RecordingSession` is started. A prior verification report may exist or be stale — render ignores it.

---

## 6. State Management

### 6.1 Backend state ownership [Proposed]

- **`ProjectService`** continues to own the single open project session and saved document; render never mutates the project model or writes YAML.
- **`JobManager`** owns tracked jobs in memory (`jobs.py`). Render jobs are kind `"render"`, title `"Render walkthrough"`, `cancellable=False`. `JobManager.succeed` sets `progress=1.0`; the UI does not display `job.progress` as a bar.
- **`RenderService`** (new, `vouchreel/app/rendering.py` to avoid collision with engine `vouchreel/render.py`) owns:
  - `_lock` guarding start/scan and serializing preflight;
  - global active render-job detection (single active render across the app, matching verification's global-by-kind concurrency semantics);
  - in-memory live progress per active job: ordered stages with state and capture counts, updated by worker callbacks and an `events.jsonl` tailer;
  - latest-run discovery under `<project_dir>/output/render/` only;
  - project hash captured at run start via `_project_hash(project)` and stored in the run manifest;
  - preflight computation via injected/default callables.
- **On disk, per run:** immutable run directory contents plus `render-run.json` manifest (GUI-owned, written atomically at terminal success/failure) and `report.json` (written by default runner on success, CLI parity). Worker receives captured `project_path`, `run_dir`, `project_sha` so closing/switching project cannot redirect output.
- **Across app restart:** jobs and live progress are gone; run directories and manifests remain; latest completed/succeeded run remains readable; jobs are never resumed. Partial dirs without terminal manifest are ignored for success presentation.
- **`Application`** wires `RenderService(projects, jobs, render_runner=None, preflight_runner=None, folder_opener=None)` and exposes `application.render`; defaults lazy-import engine modules only when used. Injected callables enable deterministic tests without a browser or FFmpeg (same pattern as `verification_runner`, `runtime.py:25-39`).

### 6.2 Live progress read model [Proposed]

`GET /api/projects/render` returns the latest run plus active job status:

```json
{
  "render": {
    "available": true,
    "runId": "run-20261231T120000Z-a1b2c3",
    "runPath": "output/render/run-20261231T120000Z-a1b2c3",
    "matchesCurrentProject": true,
    "run": { "...": "RenderRun (see §7.3)" },
    "activeJob": {
      "id": "…", "kind": "render", "title": "Render walkthrough",
      "state": "running", "progress": 0.0,
      "message": "Capturing step 4 of 12",
      "error": null,
      "createdAt": "…", "startedAt": "…", "finishedAt": null,
      "cancellable": false, "cancelRequested": false
    },
    "progress": {
      "jobId": "…",
      "runId": "run-20261231T120000Z-a1b2c3",
      "stages": [
        { "id": "preflight", "state": "done" },
        { "id": "capture", "state": "active" },
        { "id": "compose", "state": "pending" },
        { "id": "encode", "state": "pending" },
        { "id": "validate", "state": "pending" }
      ],
      "capture": {
        "status": "running",
        "totalSteps": 12,
        "completedSteps": 3,
        "currentStep": 4
      }
    }
  }
}
```

Rules:

- `activeJob`/`progress` are present only while a render job for the currently open project is pending/running (if a job is active for another project after a project switch, the new project's read model returns `activeJob: null`; starting a render anywhere returns conflict `render_already_running`).
- `stages` contain only genuinely supported stages; with the fallback Option B the list is `preflight -> capture -> render -> validate`.
- Stage states are monotonic during a run: `pending -> active -> done|failed`; failure marks the active stage failed and leaves later stages pending (never "done").
- `capture` is `null` before a capture stage starts; `status: "waiting"` until events are readable; then counts come strictly from parsing `events.jsonl` (`step_passed`/`step_failed`/`step_started`); malformed/partial JSON lines are ignored safely. `totalSteps` is the saved project workflow length captured at start.
- No percentage, ETA or synthetic interpolation exists anywhere in this model.

### 6.3 Frontend state model [Proposed]

`ExportEditor` owns local React state (no new global store/dependency):

| State | Type | Populated by | Lifecycle |
|---|---|---|---|
| `latest` | `RenderLatest \| null` | `api.render()` on mount, after terminal job, manual Refresh | Replaced on refresh/run completion |
| `loadingLatest` / `latestError` | boolean / string \| null | load calls | Cleared on retry |
| `preflight` | `RenderPreflight \| null` | `api.renderPreflight()` on mount, Recheck | Replaced on recheck; not global |
| `preflightLoading` / `preflightError` | boolean / string \| null | preflight call | Ui shows loading/error; render may remain enabled if preflight unavailable |
| `activeJob` | `JobSummary \| null` | derived from `latest.activeJob`; set on start response | Cleared on terminal; reattached on mount |
| `progress` | `RenderProgress \| null` | from `latest.progress` | Updated by polling while active |
| `runError` | string \| null | start conflict, job failure, refresh failure | Cleared on retry/new run |
| `previewUrl` / `previewError` | string \| null / string \| null | authenticated `fetchArtifactBlob(runId,"video")` on succeeded run | Object URL revoked on run change/unmount; loading/error UI |
| `failureImageUrl` | string \| null | blob fetch for `failure` if available | Revoked on change/unmount |
| `artifactView` | `{ key, title, text } \| null` | `fetchArtifactText` on user action for text artifacts | On-demand; errors shown inline; no automatic fetch of logs |
| `openFolderError` / `copied` | string \| null / boolean | open-folder/clipboard actions | Inline feedback |

Lifecycle rules:

- Polling interval 1500 ms while `activeJob.state` is `pending`/`running`, same as Verification; poll `/api/projects/render` (one call returns job state + progress). Stop on terminal/unmount; ignore transient poll errors while keeping last known state.
- On mount, if `latest.activeJob` exists (user returned while rendering) resume polling; no cancel offered.
- When a job reaches terminal state, refresh `GET /api/projects/render` once; on success fetch video blob; on failure do not fetch video; fetch failure image only if present.
- Blob lifecycle: revoke previous object URL before setting a new one and on unmount; abort/invalidate fetches when runId changes to avoid stale blobs.
- No optimistic success: UI only shows preview/facts after the server read model reports a succeeded run; button state derives from server `activeJob`.
- Preflight is loaded on mount and explicit Recheck; not automatically re-run on every poll. Start does not depend on stale preflight; load failure does not block render (engine enforces real preflight), but a loaded preflight with `ready: false` disables Render with explanatory copy.

### 6.4 State matrix (UI) [Proposed]

| Condition | Header/actions | Body |
|---|---|---|
| Loading latest/preflight | Render disabled until known; loading indicator | Skeleton/spinner text; no fake content |
| No run yet | Render enabled if preflight ready/unknown | Empty state explaining fresh render; no player/facts |
| Preflight blocked | Render disabled; Recheck enabled | Blocking checks with remediation; narration blockers if managed |
| Preflight unavailable | Render allowed; error shown with retry | Latest-run area still usable |
| Active job | Render disabled; Refresh available; no Cancel | Active banner ("continues in background, cannot be cancelled"), stage ladder with live state, capture `N/M` if available |
| Succeeded run | Render again enabled | Video preview, all-done stages, output facts, warnings/notes, artifacts, open folder/copy path, stale badge if hash differs |
| Failed run | Render again enabled | Failure banner/message, optional `failure.png`, available logs/events, no player/success facts |
| Start conflict | Render button disabled by active state | Safe banner explaining active render |
| Preview load error | — | Error text with retry/refresh; output facts/artifacts still shown; no broken player |
| Stale run (hash mismatch) | — | Explicit stale warning while still allowing playback |

---

## 7. API and Backend Needs

### 7.1 New render service module [Proposed]

Create `vouchreel/app/rendering.py` (name chosen to avoid confusion with engine `vouchreel/render.py`).

**Default runner** (lazy imports inside function, like `VerificationService._default_runner`):

```python
def _default_runner(project_path: Path, output_dir: Path) -> dict:
    from ..cli import render_project
    # default providers selected by render_project, matching CLI `render`:
    # PlaywrightCapture() and FFmpegRenderer(), write_resolved_project=True
    evidence = render_project(
        project_path, output_dir, write_resolved_project=True
    )
    (output_dir / "report.json").write_text(
        json.dumps(evidence, indent=2), encoding="utf-8"
    )
    return evidence
```

- If stage Option A is approved, the default runner constructs instrumented wrappers / `FFmpegRenderer(on_stage=...)` and forwards stage callbacks; the injectable `render_runner` signature for tests may be `(project_path, output_dir, on_stage) -> dict` or the service can keep `(project_path, output_dir) -> dict` and observe stages separately. **Recommended test-friendly signature:** `render_runner(project_path: Path, output_dir: Path, emit_stage: Callable[[str], None]) -> dict`; tests pass a fake runner that emits stages and returns evidence without starting a browser; the real runner wires `emit_stage` into the capture/renderer wrappers.
- Worker handles `render_project` exceptions as a unit: never leaks traceback; records safe code `render_failed` and message; logs only exception type to server console (`[vouchreel] render run failed: TypeError`), never paths/data (`verification.py:237-243` pattern).
- Success message may include normalized facts (e.g., "Render finished: 42.3s, 1920x1080, validation passed") derived only from evidence; on failure a fixed safe message is preferred, with logs available via artifacts. Managed-narration preflight errors are user-actionable (script/approval/audio issues) but the service should still return a bounded safe message; consider mapping `NarrationError` to a dedicated code/message with the engine's project-relative detail sanitized of absolute paths.
- Worker writes terminal `render-run.json` manifest atomically (success or failure) **after** `render_project` returns/raises. Do not write anything to the run directory before `render_project` starts, because `render_project` requires an empty directory (`cli.py:111-112`).

**Proposed manifest `render-run.json` (schema 1):**

```json
{
  "schema": 1,
  "runId": "run-20261231T120000Z-a1b2c3",
  "status": "succeeded",
  "projectSha256": "<_project_hash of saved project at run start>",
  "startedAt": "2026-12-31T12:00:00.000000+00:00",
  "finishedAt": "2026-12-31T12:00:42.000000+00:00",
  "error": null
}
```

On failure, `status: "failed"`, `error: { "code": "render_failed" | "render_preflight_failed", "message": "<safe message>" }`. `runId` is the directory name. Manifest reader validates `schema == 1`, allowed status, and string types; malformed manifest triggers a safe read error for that run (not a crash, not success). Runs with only `report.json` + `walkthrough.mp4` from a CLI placed directly at `output/render/run-*` may be recognized as succeeded with `projectSha256: null` (`matchesCurrentProject: null`); output elsewhere is not auto-discovered (mirrors verification limitation L-12, update wording in UI).

**Service methods (proposed):**

- `latest() -> RenderLatest` — no open project raises `ConflictError("no project is open", code="no_project")`; scans `<project>/output/render/` (no recursive search outside it), picks newest by manifest/report mtime; builds `RenderRun`; computes `matchesCurrentProject` via `_project_hash(session.project)` when run hash exists; attaches `activeJob`/`progress` only for the open project.
- `start_run() -> dict` — requires open project; refuses if any active render job exists (`ConflictError`, code `render_already_running`, 409); allocates fresh empty run dir; creates job (`cancellable=False`); starts daemon worker named `vouchreel-render`; returns `job.to_dict()` (optionally with `runId`). The worker reloads the saved project via `render_project(Path)`.
- `preflight() -> RenderPreflight` — requires open project; runs under a lock; no writes; see §7.4.
- `artifact(run_id, key) -> ArtifactDescriptor` — resolves typed artifact path (or raises safe `NotFoundError`); used by the API streaming handler.
- `open_folder(run_id) -> dict` — validates run directory under `<project>/output/render/`, invokes injected folder opener (default OS opener), returns `{ "opened": true, "runId": ... }`; never accepts a client filesystem path.

**`Application` wiring [Proposed]:**

```python
Application(
    ...,
    verification_runner=None,        # existing
    render_runner=None,              # new, injectable
    render_preflight_runner=None,    # new, injectable (project, project_path) -> dict
    render_folder_opener=None,       # new, injectable (Path) -> None
)
```

Expose `application.render = RenderService(...)`; keep startup light by importing `..cli`, `..doctor`, `..render` lazily inside default callables only.

### 7.2 Proposed routes [Proposed]

All routes live under `/api`, so existing Host/Origin validation and bearer-token authentication apply before routing (`api.py:91-104, 127-147`). All error responses remain safe JSON via `_send_json`/`_send_error_json`.

| Method | Path | Body | Success (200) | Notable errors |
|---|---|---|---|---|
| `GET` | `/api/projects/render` | — | `{ "render": RenderLatest }` | 409 `no_project`; 500 `render_run_invalid` for corrupt manifest/read failure |
| `POST` | `/api/projects/render/run` | `{}` | `{ "job": JobSummary }` (+ optional `runId`/`runPath`) | 409 `no_project`, 409 `render_already_running`; 500 `render_output_error` |
| `GET` | `/api/projects/render/preflight` | — | `{ "preflight": RenderPreflight }` | 409 `no_project`; safe 500 `render_preflight_failed` |
| `GET` | `/api/projects/render/runs/{runId}/artifacts/{artifactKey}` | — | binary/text artifact (`200`, or `206` for Range) | 401 unauthorized; 404 `render_run_not_found` / `render_artifact_not_found`; 409 `no_project`; 416 range |
| `POST` | `/api/projects/render/open-folder` | `{ "runId": "run-..." }` | `{ "opened": true, "runId": "run-..." }` | 409 `no_project`; 404 `render_run_not_found`; 500/501 `open_folder_failed`/`open_folder_unsupported` |

`GET /api/jobs` and `GET /api/jobs/<id>` continue to expose the job; the render read model provides the richer live status needed by the UI. No cancel route is added.

### 7.3 Read model shapes [Proposed]

```ts
interface RenderLatest {
  available: boolean;
  runId: string | null;
  runPath: string | null;               // project-relative, e.g. "output/render/run-..."
  matchesCurrentProject: boolean | null; // null when no run/hash unavailable
  run: RenderRun | null;
  activeJob: JobSummary | null;          // only for open project's active render job
  progress: RenderProgress | null;       // present only while activeJob is active
}

interface RenderRun {
  runId: string;
  runPath: string;                       // project-relative
  status: "succeeded" | "failed";
  projectSha256: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  output: RenderOutput | null;           // null on failure / no report
  artifacts: RenderArtifact[];
  error: { code: string; message: string } | null;
}

interface RenderOutput {
  filename: "walkthrough.mp4";
  durationSeconds: number;               // from validate_output
  resolution: [number, number];          // [1920, 1080]
  fps: number;                           // 30
  decode: "passed";
  bytes: number;
  audio: { codec: string; decode: string } | null;
  stepsPassed: number | null;            // report.json
  assertionsPassed: number | null;       // report.json
  visual: {
    summary: Record<string, unknown> | null;
    warnings: string[];
    notes: string[];
    report: "visual-report.json";
  } | null;
}

interface RenderArtifact {
  key: string;                           // allow-listed artifact key
  label: string;                         // "Walkthrough video", "Subtitles", ...
  filename: string;                      // display name only
  kind: "video" | "image" | "subtitles" | "events" | "report" | "log";
  bytes: number | null;
  available: boolean;
}

interface RenderProgress {
  jobId: string;
  runId: string | null;
  stages: { id: "preflight" | "capture" | "compose" | "encode" | "validate" | "render";
            state: "pending" | "active" | "done" | "failed" }[];
  capture: {
    status: "waiting" | "running" | "complete";
    totalSteps: number;
    completedSteps: number;
    currentStep: number | null;
  } | null;
}

interface RenderDiagnostic {
  name: string;
  status: "PASS" | "WARNING" | "FAIL" | "INFO";
  message: string;
  remediation: string | null;
}

interface RenderNarrationPreflight {
  managed: boolean;
  state: "approved" | "not_approved" | "stale" | "invalid" | "not_applicable";
  ready: boolean;
  reasons: string[];
  message: string | null;                // preflight error/summary when managed
}

interface RenderPreflight {
  checkedAt: string;
  projectSha256: string;
  ready: boolean;
  blockingCount: number;
  warningCount: number;
  checks: RenderDiagnostic[];            // doctor.run_checks output verbatim (see §7.4)
  narration: RenderNarrationPreflight;
}
```

Mapping rules:

- Read model values are direct copies/renames of engine facts; the frontend must not recompute validation, counts, warnings or staleness.
- Absolute paths from engine evidence (`validate_output.path`, report `path`) are not exposed as output paths; read model exposes project-relative `runPath` and artifact keys only. If `report.json` is served as an artifact, note it contains the CLI evidence including an absolute path; it remains a local project-scoped file, or the artifact response may keep it as-is with the UI not surfacing the path.
- `visible` artifact list is derived from actual file existence with the fixed allow-list; absent files have `available: false` (or are omitted; proposed: include only available artifacts in the list, with optional fixed diagnostic rows for absent logs in failure view).

### 7.4 Preflight semantics [Proposed]

`RenderService.preflight()` calls injected/default `render_preflight_runner(project, project_path)`:

1. **Doctor render checks:** `doctor.run_checks(project)` (FFmpeg discovery/filters/encoders, browser launch/version, configured font). This is the render-relevant subset of `vouchreel doctor`; it excludes optional TTS/optional-engine notices, which are Narration Studio concerns and never block rendering (SAPI TTS diagnostics never emit `FAIL`; `doctor.py:681-797` notes optional). Map each `Diagnostic` verbatim: `{name, status, message, remediation}`. `blockingCount` counts `FAIL`; `warningCount` counts `WARNING`; `INFO`/`PASS` are informational/ready.
2. **Managed narration state (read-only):**
   - If `is_managed_project(project)` is `None`: `{ managed: false, state: "not_applicable", ready: true, reasons: [], message: null }`.
   - Else load script/approval state for display (`load_script` + `check_approval` -> `state`, `reasons`) and attempt `preflight_managed_narration(source, project)` to validate approval + manifest/audio integrity exactly as render will. If it raises, `ready: false`, `message` = sanitized engine error (project-relative detail); if approval state was unavailable/unreadable, `state: "invalid"`. No files are written.
3. `ready = no FAIL check and narration.ready`.
4. No caching: each request probes real state; requests are serialized by a service lock so concurrent UI loads do not launch parallel browser probes. Because `ThreadingHTTPServer` handles requests on per-request threads, the probe does not block other API calls; UI shows a loading state. `checkedAt` is UTC ISO timestamp; `projectSha256` is `_project_hash(session.project)`.
5. Preflight errors are returned as safe `AppError` (`render_preflight_failed`), never a fake "ready" result. Preflight does not install dependencies, write approvals or modify project files.

**Performance note:** Browser probing launches and closes a real browser (`doctor._probe_browser`), and FFmpeg probing runs version/filter/encoder checks; preflight can take seconds. Tests inject `render_preflight_runner` and never probe real tools. Frontend disables Render only when a successfully loaded preflight has `ready: false`.

### 7.5 Artifact serving details [Proposed]

**Typed allow-list (per project, per discovered run):**

| `artifactKey` | File under run directory | Content-Type | Kind / notes |
|---|---|---|---|
| `video` | `walkthrough.mp4` | `video/mp4` | Main preview; only meaningful when run succeeded and validation passed |
| `subtitles` | `walkthrough.srt` | `application/x-subrip; charset=utf-8` | Side artifact |
| `events` | `events.jsonl` | `application/jsonl; charset=utf-8` or `text/plain; charset=utf-8` (consistent) | Capture events |
| `report` | `report.json` | `application/json; charset=utf-8` | CLI evidence; contains absolute walkthrough path in raw file |
| `visual-report` | `visual-report.json` | `application/json; charset=utf-8` | Visual diagnostics |
| `failure` | `failure.png` | `image/png` | Capture failure only |
| `ffmpeg-log` | `ffmpeg.log` | `text/plain; charset=utf-8` | Render failure diagnostics |
| `validation-log` | `validation.log` | `text/plain; charset=utf-8` | Validation diagnostics |
| `keyframe-NN` (e.g. `keyframe-01`) | `keyframes/step-NN.png` | `image/png` | Only if file exists; regex `^keyframe-(\d{2})$` for 1-based step numbers |

**Containment/validation:**

- Resolve `runId`: must match `^run-[0-9A-Za-z_-]+$` (or be an exact entry name returned by `latest`) and resolve under `<project_dir>/output/render/`; reject `..`, absolute paths, URL-encoded separators, unknown keys, and any target outside the resolved run directory (`Path.resolve()` + `relative_to` checks). Reject symlink escapes. Never accept an arbitrary path query parameter.
- Auth: route sits under `/api` and inherits bearer-token requirement; no token in query strings. CSP remains unchanged (`media-src 'self' blob:`, `img-src 'self' data: blob:` — `api.py:361-365`).
- Response: `Content-Type`, `Content-Length`, `Cache-Control: no-store`, security headers, `Content-Disposition: inline; filename="..."` (video/image) or `attachment`/inline for text (UI fetches via JS anyway); stream file in chunks, not a single huge `read_bytes()`. Support `HEAD` and single `Range: bytes=start-end` (`206 Partial Content`, `Content-Range`, `Accept-Ranges: bytes`; `416` for unsatisfiable) for standard media clients/future compatibility.
- Implementation point: current `_dispatch` always calls `_route_api` then `_send_json` for `/api` GET (`api.py:98-107`). Add a pre-route branch (or response descriptor) for the typed artifact path that still applies `_check_host`, `_check_origin`, `_require_token`, `_read_json` only when needed, and returns either streamed bytes or the normal JSON error. Do not route artifacts through static file serving.
- Frontend transport: because `<video src>`/`<img src>` cannot attach the `Authorization` header, `api.ts` fetches the artifact with the bearer header and returns a `Blob`; `ExportEditor` creates `URL.createObjectURL(blob)` and revokes it on cleanup. This keeps auth intact and works under the existing CSP (`blob:` allowed). Memory cost is one copy of the MP4 per preview; document as a risk, with a future short-lived scoped media ticket as a possible optimization (not proposed now).
- `events.jsonl` and logs may contain local URLs/selector text but no secrets are introduced by serving the project's own files; error messages must not include file contents; logs remain behind auth and are fetched only on explicit user action.

### 7.6 Open-folder implementation [Proposed]

- `POST /api/projects/render/open-folder` body must contain `runId` string (or omit to open latest run; proposed: require `runId` matching the displayed run to avoid ambiguity). Resolve/validate exactly as artifact containment. Allow opening any discovered run directory (succeeded or failed) so users can inspect logs/failure artifacts; do not open arbitrary paths or project root.
- Default opener: `os.startfile(folder)` on Windows (`sys.platform == "win32"`); on other platforms raise safe `open_folder_unsupported` (500/501) without shell invocation. Inject `render_folder_opener` in `Application` for tests; tests assert only contained run folder is passed and arbitrary client paths are rejected.
- The action is only triggered by explicit button click; no auto-open after render.

### 7.7 Error codes and safe messages [Proposed]

| Code | HTTP | Meaning |
|---|---|---|
| `no_project` | 409 | No open project (all render routes) |
| `render_already_running` | 409 | A render job is active |
| `render_output_error` | 500 | Could not create fresh run directory/filesystem failure |
| `render_failed` | job error | Worker render failed; safe message; logs via artifacts |
| `render_preflight_failed` | job error / 500 | Managed narration render preflight failed (job) or preflight endpoint failed (safe) |
| `render_run_invalid` | 500 | Manifest/read model corrupt or unrecognized |
| `render_run_not_found` | 404 | Unknown/removed run directory |
| `render_artifact_not_found` | 404 | Unknown key or missing/unavailable file |
| `open_folder_failed` / `open_folder_unsupported` | 500 | OS opener failure / platform unsupported |

No traceback, absolute filesystem path, token or raw engine log is included in JSON error messages. `AppError.to_dict()` already produces safe error payloads (`app/errors.py`).

### 7.8 CLI and engine preservation [Proposed]

- CLI commands (`render`, `verify`, `doctor`, `record`, narration commands) remain unchanged in behavior and output.
- If stage Option A is approved: add optional `on_stage: Callable[[str], None] | None = None` to `FFmpegRenderer.__init__` (currently no custom `__init__`), default `None`; emit `"compose"` at start of `render` and `"encode"` immediately before the first FFmpeg execution (after cards/subtitles are prepared). Keep default renderer behavior byte-identical when `on_stage is None`; no changes to `Renderer` protocol signature or `render_project` signature.
- The GUI default runner composes small wrappers: marks `"preflight"` before `render_project`, marks `"capture"` via a capture-provider wrapper (or before/after capture), passes `FFmpegRenderer(on_stage=...)` (Option A), marks `"validate"` when the renderer returns (validation runs immediately after), and marks completion when `render_project` returns. If Option A is declined, emit only `preflight`, `capture`, `render`, `validate` and show the 4-stage ladder.
- Manifest/report writing is GUI-owned; no engine report-schema change.

---

## 8. Risks, Decisions and Genuine Blockers

### 8.1 Risk register

| Risk | Evidence | Severity | Mitigation / decision |
|---|---|---|---|
| No artifact/media endpoint blocks preview and failure images | API JSON-only (`api.py:91-121`); no binary routes; CSP already allows `blob:`/`'self'` | **Blocker** for preview | Implement typed artifact route + streaming/Range in slice 2; fetch-to-blob preview; CSP unchanged |
| No render job/run service/read model | Only verification exists (`app/verification.py`); no render routes | **Blocker** for tracked render | Mirror VerificationService with manifest/read model in slice 1 |
| No open-folder route (B7) | No route/helper in `app/` | **Blocker** for Open folder action | Explicit typed route with injected opener in slice 2 |
| Compose/Encode stage split unsupported | No callback in `FFmpegRenderer.render`; `run_ffmpeg` subprocess.run (`render.py:94-103, 792-988`) | Medium | Approve additive `FFmpegRenderer(on_stage=None)` (Option A) or ship truthful 4-stage ladder (Option B); never fake stages |
| Cancellation impossible | No engine hook/cancel route; Playwright sync capture | Medium | `cancellable=False`, no Cancel button, explicit "continues in background/cannot be cancelled" banner; new limitation |
| App exit interrupts render job / leaves partial dir | Daemon worker + `subprocess.run`; `JobManager` in-memory | Medium | Manifest only terminal; ignore incomplete dirs for success; run dir never reused; UI latest run from disk after restart; document limitation |
| Mutually switching/closing project during active render | Worker captures project_path/run_dir; ProjectService single session | Medium | Global single active render; read model attaches active job only when project matches; worker writes only captured run dir; test start conflict; document behavior |
| Managed narration render writes `plan.json` side effect | `render.py` `write_plan(plan, plan_path(...))` at line 838 | Low-Medium | Existing CLI parity; disclosed; not a project YAML/recording write; don't claim read-only |
| Preflight probes launch a browser and take seconds | `doctor.run_checks` uses `_probe_browser`; FFmpeg probes subprocess | Medium | Request thread + lock; loading UI; injectable runner for tests; no writes; Recheck explicit |
| Preflight readiness vs render race (env changes) | Environment can change after preflight | Low | Engine still enforces real preflight; preflight is advisory gating only; failure path safe |
| Packaged WebView2 lacks H.264/AAC playback or blob playback issues | No packaged playback test exists | **Blocker if fails** for preview acceptance | Verify a real rendered MP4 in packaged WebView2 early in slice 4; keep Open folder fallback; if codec unsupported decide with product owner |
| Large MP4 loaded into memory via blob | Auth header required; fetch-to-blob duplicates file | Low-Medium | One preview at a time; revoke URLs; stream server response; document memory note; future scoped media ticket only if needed |
| Artifact serving path traversal/leak | New binary endpoint | High if careless | Typed keys + runId regex + resolve/relative_to containment; auth inherited; tests for traversal/unknown keys/cross-project; no arbitrary paths |
| Raw `report.json` exposes absolute path | `validate_output` path field stored in report | Low | Read model exposes relative paths only; artifact remains local/auth; optionally normalize when serving |
| Failure state ambiguity (partial files exist) | FFmpeg/validation failure may leave files | Medium | Success only from report+manifest `succeeded` + validation evidence; failure UI never plays partial video; logs via typed keys |
| Stale render shown as current | No hash in engine report | Medium | Store `_project_hash` in GUI manifest at start; compare in read model; stale badge |
| Render history ambiguity / CLI outputs elsewhere | D7 deferred; Verification pattern scans only `output/verification/` | Low | Scan only `<project>/output/render/`; UI explains CLI output elsewhere is not discovered; update limitation notes |
| Stage/capture polling race (events file partial) | `events.jsonl` appended live | Low | Tolerant line parser; ignore malformed/partial lines; counts never exceed total; displaying "Launching browser" until readable |
| Output format/resolution expectations | Only fixed profile exists | Medium (scope) | State fixed profile in Output Facts; expose no unsupported options; if product needs options, separate engine scope |
| Recording availability/status expectation | No recording read model; render always captures fresh | Medium (scope) | Honest static copy; no fake status; recording status API out of scope (GUI-07) |
| No browser automation in frontend checks | L-01 | Low-Medium | Pure helper Node checks + backend pytest + manual packaged acceptance per checklist |
| No new dependencies desired | Project rules | — | Use stdlib + existing packages only; no new npm/pip deps |

### 8.2 Proposed decisions for approval

| ID | Decision | Options | Recommendation |
|---|---|---|---|
| **D5-01** | Run directory layout and manifest | (a) project `<project>/output/render/run-<stamp>-<hex>/` + GUI `render-run.json` manifest + CLI-parity `report.json`; (b) arbitrary user output folder | **(a)** — mirrors verification, project-scoped artifact containment, fresh per attempt; CLI outputs elsewhere not auto-discovered |
| **D5-02** | Stage granularity | (a) additive `FFmpegRenderer(on_stage=None)` giving Preflight/Capture/Compose/Encode/Validate; (b) no engine change, 4-stage Preflight/Capture/Render/Validate | **(a)** recommended (small, default-off, preserves CLI/protocol); **(b)** acceptable fallback if engine edits are declined — never fake Compose/Encode |
| **D5-03** | Preview transport | (a) authenticated fetch-to-Blob via `api.ts` + server Range/HEAD support; (b) one-time scoped media ticket URL; (c) external player only | **(a)** for v1 (keeps bearer auth, CSP unchanged); (b) deferred; (c) not sufficient for preview acceptance |
| **D5-04** | Preflight scope | (a) `doctor.run_checks(project)` (FFmpeg/Browser/Font) + read-only managed narration preflight, on demand, serialized, injectable; (b) full doctor incl. optional TTS/optional-engine notices | **(a)** — render-relevant; TTS/sherpa optional notices are Narration Studio scope; CLI doctor unchanged |
| **D5-05** | Render gating by preflight | (a) disable Render only when loaded preflight `ready: false`; allow if preflight unavailable; engine always enforces; (b) block render until preflight loaded | **(a)** — avoids dead UI if preflight probe fails; loading preflight quickly normally; start conflict still handled |
| **D5-06** | Open-folder scope | (a) required `runId`, validated under project `output/render/`, explicit click only, injected opener; (b) open project folder | **(a)** — opens the run folder the UI shows; no arbitrary path |
| **D5-07** | Workspace label | (a) keep existing `workspaceSections` label "Export Workspace" (GUI-02 D10); (b) rename to "Render / Export" | **(a)** per existing navigation contract; page copy may use "Render & export" |
| **D5-08** | Cancellation | (a) none, `cancellable=False`, honest copy; (b) add `Popen`/cancel extension | **(a)** now; (b) out of scope unless separately approved |
| **D5-09** | Render/record/verify separation | (a) render only runs fresh capture in run dir; static copy; no recording/verification status API; (b) show recording/verification status read models | **(a)** — no storage or read models exist; (b) new scope (GUI-06/07/verification integration) |

### 8.3 Genuine blockers vs non-blockers

**Genuine external/implementation blockers before GUI-05 acceptance:**

1. Artifact/media serving endpoint does not exist (B2) — blocks preview/failure image/log viewer. Feasible to add; CSP already ready.
2. Render job service + run directory + manifest/read model do not exist — blocks the core Export journey.
3. Open-folder route does not exist (B7) — blocks the "Open folder" expectation; trivial contained addition once approved.
4. Compose/Encode separation requires an additive engine hook — blocks the exact 5-stage design until D5-02 is decided; a truthful 4-stage design remains possible.
5. Packaged WebView2 H.264/AAC playback is not yet verified — potential blocker for in-app preview acceptance; must be tested on the packaged build with a real render.
6. No cancellation support — blocks offering cancel (not a blocker for a no-cancel design; do not claim it).

**Not blockers (must be represented honestly rather than fabricated):**

- No FFmpeg percentage, no ETA, no render history list (D7 deferred; show latest run only).
- No format/resolution/quality choices; fixed validated profile.
- No recording availability/status read model; render does not reuse recordings.
- No verification report dependency; render does not run verification.
- Failure artifacts are conditional (`failure.png` only after capture failure; logs depend on stage reached).

**Explicitly out of scope for GUI-05:** render history browser, cancellation/FFmpeg process control, resolution/codec/format selection, GIF/WebM exports, multi-file batch rendering, recording studio functions, narration script/approval/synthesis UI, waveform, verification report integration, render provider import UI, cloud upload/sharing, auto-render on save.

---

## 9. Refined GUI-05 Acceptance Cases (Proposed — Not Executed)

> **Status: Planned.** These refine GUI05-QA-01..05 from `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` §7 against the proposed GUI-05 design and add GUI05-QA-06..08 for gaps not covered by the provisional cases (empty/invalid states, run reattachment/no-cancel honesty, saved-document/staleness/separation). No test has been executed or added for GUI-05; every case remains `Planned`. The master checklist is **not modified by this reconnaissance**; when GUI-05 is implemented, replace the provisional §7 cases with these expectations, update evidence/classifications, update limitation L-10 and add the proposed limitations below. Existing engine tests are cited only as existing coverage foundation, not as GUI-05 acceptance.

**Proposed limitations to add/update when GUI-05 lands (for the master checklist):**

- Render jobs cannot be cancelled (no cooperative hook in `PlaywrightCapture`/`FFmpegRenderer`/`run_ffmpeg`); concurrent renders are refused and closing the app interrupts a running render, leaving a non-reusable partial run directory. UI offers no Cancel control.
- Render output profile is fixed: 1920x1080, 30 fps, H.264/AAC MP4; no resolution/codec/format/quality options are exposed.
- GUI render run discovery honors `<project>/output/render/` and its run subdirectories only; CLI renders elsewhere are not auto-discovered (mirrors L-12 wording).
- Render preflight exposes doctor's render-relevant checks (FFmpeg/Browser/Font) plus managed-narration preflight; optional TTS/neural-engine notices are outside Export Workspace.
- In-app preview relies on WebView2 H.264/AAC/Blob playback; packaged desktop verification is a manual acceptance gate.

### GUI05-QA-01 — Preflight checklist reflects real readiness

- **Scenario:** Open Export for a project with real doctor and managed-narration conditions; inspect preflight before rendering; resolve a blocker and recheck.
- **Objective:** Verify preflight summarizes actual render readiness and narration integrity, never a hard-coded or fabricated "Ready".
- **Preconditions:** Disposable project; controllable/injected doctor diagnostics (or a knowingly missing FFmpeg/browser) and managed narration script/approval state (approved, not approved, stale, invalid) plus a non-managed project variant; GUI-05 implemented.
- **Steps:**
  1. Open Export and inspect the preflight panel while loading and once resolved.
  2. Compare each listed check (status, name, message, remediation), blocking/warning counts and narration state/reasons with `doctor.run_checks(project)` output and `check_approval`/`preflight_managed_narration` results for the saved project.
  3. Confirm a non-managed project shows narration as not applicable; confirm `FAIL` items block Render while `WARNING`/`INFO` do not.
  4. Resolve a blocker (or change injected state) and click Recheck / leave and re-enter Export.
  5. Compare `GET /api/projects/render/preflight` with no open project and with an injected preflight failure.
- **Expected result:** Preflight lists doctor render diagnostics verbatim (PASS/WARNING/FAIL/INFO with name, message, remediation), distinguishes blocking `FAIL` from advisory `WARNING`/`INFO`, shows managed narration state/reasons and preflight integrity result, updates on Recheck to reflect changed state, includes `checkedAt` and `projectSha256`, and renders an honest loading/error state if preflight is unavailable; no hard-coded readiness, no install/repair side effects, no writes to project/narration files; no open project returns structured `no_project` conflict.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing engine foundation: `tests/test_doctor.py` (FFmpeg/browser/font diagnostics + `run_checks`), `tests/test_narration_script.py`, `tests/test_narration_alignment.py` (approval/preflight); existing UI patterns `VerificationEditor.tsx` error/empty states. Planned (not yet written/executed): `tests/test_app_render.py` preflight tests with injected `render_preflight_runner` (PASS/WARNING/FAIL/INFO passthrough, blocking/warning counts, narration states approved/not_approved/stale/invalid/not_applicable, refresh reflects changed injected result, no-project conflict, safe failure); manual UI check on disposable project and real doctor/narration states. **Automation gap:** React preflight rendering is manual (L-01).

### GUI05-QA-02 — Render as tracked job with truthful stages and fresh run directory

- **Scenario:** Start a render and observe job/stage state and capture progress; verify run-directory allocation and concurrency handling.
- **Objective:** Verify rendering uses the shared job/run infrastructure, reports only real progress/stages, and never reuses a non-empty run directory.
- **Preconditions:** Renderable disposable project (or injected slow/fake render runner emitting stages) with a working browser/FFmpeg for the integrated run; GUI-05 implemented.
- **Steps:**
  1. Start Render; inspect job state and stage ladder at Preflight/Capture/Compose/Encode/Validate (or the approved 4-stage fallback) while running; compare capture `N/M` text with `events.jsonl` `step_started`/`step_passed` records at sampled moments.
  2. Attempt a second render while the first is active.
  3. After completion/failure, inspect `<project>/output/render/run-*` directories: each attempt is a fresh empty-at-start directory; start another render and confirm a new directory is allocated and the old one is untouched; confirm non-empty temp directories are never passed to `render_project` (engine still rejects non-empty output).
  4. Leave Export and return while a job is active; confirm state/reattachment as in QA-07.
  5. Inspect UI and API for fabricated percentages, ETA, or a Cancel control.
- **Expected result:** Render runs as a tracked job in a daemon worker with job kind `render`, `cancellable: false`, states pending/running/succeeded/failed accurate; each attempt gets a fresh unique empty run directory under `output/render/` and never reuses or writes into a prior run; concurrent start returns `render_already_running`; stage ladder shows only genuinely emitted stages and states (Preflight -> Capture -> Compose -> Encode -> Validate with approved callback, or truthful Preflight -> Capture -> Render -> Validate), capture `Step N of M` comes from real events and never exceeds total, no fabricated percentage/ETA appears, and no Cancel control exists.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing engine/pipeline foundation: `tests/test_orchestration.py` (`test_render_cli_accepts_empty_destination`, `test_render_cli_preserves_nonempty_destination`, `test_cli_delegates_to_render_project`), `tests/test_contracts.py`, `tests/test_audio_render.py`; existing job/run pattern `tests/test_app_verification.py` (`test_concurrent_run_is_refused_and_failure_is_safe`), `tests/test_app_jobs.py`, `vouchreel/app/verification.py`; planned (not yet written/executed): `tests/test_app_render.py` (fake runner job lifecycle, active-job conflict, run-dir uniqueness/non-reuse, manifest terminal states, progress/event-tail parsing including partial/malformed lines, stage callback order unit test if Option A approved), `frontend/scripts/renderPresentation.checks.ts` (stage ladder state/copy), manual real run comparison. **Automation gap:** no browser UI test; real stage/capture timing check manual/integrated.

### GUI05-QA-03 — Successful render: video preview and output facts

- **Scenario:** Complete a real render and inspect the in-app preview, output facts, artifacts and stale-match state.
- **Objective:** Verify the finished deliverable is playable in the app under the existing security model and reported truthfully from engine evidence.
- **Preconditions:** Renderable disposable project with working browser/FFmpeg; packaged Windows build for WebView2 playback; GUI-05 implemented.
- **Steps:**
  1. Run Export on a saved project to completion.
  2. Confirm the run read model reports success, stage ladder completion, and Output Facts.
  3. Compare Output Facts (duration, 1920x1080, 30 fps, decode passed, bytes, audio AAC/passed or absent, steps/assertions passed, visual warnings/notes) with `validate_output`, `report.json`, `visual-report.json` and files in the run directory.
  4. Fetch the video via the typed artifact route/read model and play it in the packaged app's `<video controls>` preview; check seeking/playback and that CSP was not widened.
  5. Inspect listed side artifacts against files on disk; confirm no unsupported format/resolution/fps/codec controls exist.
  6. Edit and save the project, return to Export, confirm stale-match indicator; render again and confirm new run/hash and match status.
- **Expected result:** A validated `walkthrough.mp4` plays in the packaged app (H.264/AAC support confirmed) using an authenticated project-scoped artifact fetched via bearer header to a blob URL under the unchanged CSP; output facts match engine evidence exactly with no recomputation/fabrication; output profile is shown as fixed 1920x1080/30 fps/H.264+AAC MP4 with no format/resolution selectors; available side artifacts are listed truthfully (`available` matches disk); success state is clear; after a later saved edit the previous run is clearly marked stale and a rerender produces a fresh run with the new project hash.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing engine foundation: `tests/test_orchestration.py` (`test_render_project_returns_evidence_dict`), `tests/test_contracts.py`, `tests/test_audio_render.py`, `validate_output` contract in `vouchreel/render.py:991-1007`; planned (not yet written/executed): `tests/test_app_render.py` (success read model from injected runner evidence/`report.json`/`visual-report.json`, output facts passthrough, staleness hash after saved edit, manifest/read model validation), `tests/test_app_api.py`-style artifact tests (video content type/bytes/auth), frontend pure helper checks for fact formatting/labels. **Manual/integrated gate:** packaged WebView2 playback/seeking of a real render (not covered by any existing automation; L-01, L-09).

### GUI05-QA-04 — Render failure presentation

- **Scenario:** Force deterministic render failures (managed narration preflight, capture failure, FFmpeg/validation failure) and inspect job/UI/artifacts.
- **Objective:** Verify failures are safe, actionable, correctly attributed, and never presented as success or valid video.
- **Preconditions:** Disposable project and/or injected failing render runner; separate real failure cases where feasible (e.g., unapproved managed narration, bad selector/missing dependency, FFmpeg failure); GUI-05 implemented.
- **Steps:**
  1. Trigger each failure class (injected runner error; capture failure yielding `failure.png`; renderer failure yielding `ffmpeg.log`; validation failure yielding `validation.log`).
  2. Inspect job state/message, run manifest, read model and UI failure panel.
  3. Verify which failure/artifact files actually exist and are offered, and that no player/success facts are shown.
  4. Retry and confirm a new fresh run directory is used and the failed directory remains diagnosable.
- **Expected result:** Job enters `failed` with a safe user-facing message (no traceback, absolute paths, secrets or raw log spam); the run manifest records failed status/error; UI shows a failure panel and no success state/preview, including when partial MP4/intermediate files exist on disk; `failure.png` is shown only when actually produced (capture failure), logs (`ffmpeg.log`, `validation.log`, `events.jsonl`) are reachable via typed artifacts only when present; failed run directories are never reused; app remains usable and retry works.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing engine behavior: `vouchreel/browser.py:919-923` (`failure.png` on capture failure), `vouchreel/render.py:94-103` (`ffmpeg.log` on failure), `vouchreel/cli.py:114-121` (managed narration preflight), `vouchreel/narration_alignment.py:559-633`; existing safe error pattern `tests/test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe`, `tests/test_app_api.py::test_api_error_shapes_are_safe`; planned (not yet written/executed): `tests/test_app_render.py` injected failure runner cases (safe job error, failed manifest, artifact availability mapping, no success facts, fresh dir on retry), artifact tests for failure/log keys; manual real failure inspection. **Automation gap:** React failure UI visual/manual.

### GUI05-QA-05 — Output access and open-folder safety

- **Scenario:** Use post-render open-folder and artifact access; probe authentication, containment and open-folder constraints.
- **Objective:** Verify local media/file access is explicit, authenticated, project-scoped and cannot read or open arbitrary paths.
- **Preconditions:** Completed (and failed, for logs) render run; running app token/port; injectable folder opener for automated tests; GUI-05 implemented.
- **Steps:**
  1. Request typed artifact endpoints for allowed keys; verify bytes/content type/size match files; probe `Range`/`HEAD` if implemented.
  2. Request artifacts with no/invalid token, unknown `runId`, unknown key, traversal/encoded traversal (`..`, `%2e%2e`, slashes), cross-project run IDs and paths outside the run directory; verify rejection.
  3. Confirm CSP response headers still restrict `media-src`/`img-src` to `'self' blob:`/data and no wildcard CORS/token-in-URL was introduced; confirm preview fetch used `Authorization` header.
  4. Trigger "Open folder" via explicit click; confirm injected/OS opener receives only the validated run directory; test unavailable/invalid runId and unsupported platform behavior.
  5. Confirm clipboard copy path uses the displayed project-relative run path only and no filesystem path is accepted from the client.
- **Expected result:** Artifact endpoint requires auth, serves only typed allow-listed files within the open project's `output/render/run-*` directory, rejects traversal/unknown keys/cross-project/outside paths safely, and never exposes arbitrary files; CSP remains unchanged and same-origin/Blob media loads; Open folder runs only on explicit action, only for a validated run directory, never for client-supplied paths, and fails safely if the OS opener is unavailable; no shell command is built from request data.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** Existing security baseline: `tests/test_app_api.py` (auth/origin/host/error shape/static traversal), `vouchreel/app/api.py:1-9, 127-147, 312-370`; existing containment pattern `vouchreel/app/verification.py:109, 119-135`; planned (not yet written/executed): `tests/test_app_render.py` or API security tests for artifact allow-list/containment/traversal/unknown key/cross-project/range/head, open-folder injected opener and invalid runId; manual packaged Explorer check. **Automation gap:** actual Explorer window behavior is manual.

### GUI05-QA-06 — Empty, invalid and error states

- **Scenario:** Exercise Export with no render yet, corrupt/unrecognized manifest or report, unavailable preflight, failed preview fetch, and API calls without an open project.
- **Objective:** Verify non-happy states are safe, recoverable and never display fabricated results.
- **Preconditions:** Disposable project with controllable `output/render/` contents; ability to inject failing preflight/preview fetch/API conditions; GUI-05 implemented.
- **Steps:**
  1. Open Export with no `output/render/` contents.
  2. Place a malformed/unrecognized `render-run.json` (or `report.json`) in a discovered run directory and refresh.
  3. Simulate preflight request failure and preview/artifact fetch failure; inspect UI.
  4. Call render/preflight/artifact/open-folder endpoints with no open project.
  5. Start with an active job present for another project (after switching) and refresh.
- **Expected result:** No run shows an explanatory empty state (`available: false`) with no fake player/facts; corrupt manifest/report produces a safe read error rather than success/garbage; preflight failure shows an error/retry while latest run remains usable; preview fetch failure shows an error with retry/refresh and no broken player; no-project calls return structured `no_project` conflicts; an active job for another project is not misattributed to the open project; app remains usable and recoverable.
- **Classification:** A. Automated, B. Manual
- **Status:** Planned
- **Evidence:** Existing patterns: `tests/test_app_verification.py` (`test_no_report_yet_is_available_false`, `test_invalid_report_file_is_reported_not_served`, `test_verification_requires_open_project`), `tests/test_app_api.py::test_api_error_shapes_are_safe`, `vouchreel/app/verification.py:118-161`; planned (not yet written/executed): `tests/test_app_render.py` empty/corrupt manifest/read error/no-project/cross-project active-job tests; frontend helper state checks; manual UI state matrix. **Automation gap:** React loading/error rendering is manual (L-01).

### GUI05-QA-07 — Run lifecycle, reattachment and no-cancel honesty

- **Scenario:** Start a render, navigate away and back/refresh while active, inspect cancel/progress affordances, and test terminal updates and app restart.
- **Objective:** Verify job tracking survives section navigation within the app, no cancellation capability is claimed, and restart behavior is honest.
- **Preconditions:** Slow/injected render runner or sufficiently long real render; disposable project; GUI-05 implemented.
- **Steps:**
  1. Start render; navigate to another section (including a dirty Workflow/Presentation editor and confirm the dirty guard) and back to Export; reload the browser UI within the same app process if feasible.
  2. Inspect for Cancel, fabricated percentages, ETA or simulated stage transitions; verify banner copy.
  3. Observe terminal success/failure updates after return.
  4. Restart the app/service while/after a render (or simulate missing active job) and inspect latest-run read model and UI.
  5. Check that the dirty guard does not claim Export has unsaved edits (Export is read-only) and that rendering always uses the saved file.
- **Expected result:** Active render job/progress is reloaded on mount and polled to terminal; navigation does not lose tracking; no Cancel control or cancel route/API is offered (`cancellable: false`), banner explains background continuation and no cancellation; stage/capture state updates only from real server/event data; terminal state refreshes read model and preview/failure; after app restart no job is shown as running/resumed, incomplete unmanifested dirs are not presented as success, and the latest completed run remains visible; app-level dirty guard still protects Workflow/Presentation leaving, while Export adds no dirty state.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing patterns: `tests/test_app_verification.py::test_concurrent_run_is_refused_and_failure_is_safe`, `tests/test_app_jobs.py` lifecycle/cancellation model, `vouchreel/app/verification.py:167-254` (`cancellable=False`), `frontend/src/screens/VerificationEditor.tsx:123-157` (reattach/poll), `vouchreel/app/jobs.py` (in-memory jobs); planned (not yet written/executed): `tests/test_app_render.py` active-job reattach read model, concurrent refusal, no cancel route, latest-after-restart ignoring incomplete dirs; manual navigation/restart check. **Known limitation:** render cannot be cancelled; app exit interrupts active run.

### GUI05-QA-08 — Saved-document source, staleness and separation from verification/recording

- **Scenario:** Render with unsaved editor changes, edit/save after a render, and run render without any prior verification/recording; verify render does not mutate verification or recording outputs.
- **Objective:** Verify render executes only the saved project file, staleness is accurately reported, and verification/recording/render stay separate.
- **Preconditions:** Disposable project with workflow/presentation editable; no verification report/recording session initially (variant with existing stale verification/recording outputs too); GUI-05 implemented.
- **Steps:**
  1. From a clean project run render; confirm no `output/verification/` report or `recordings/` files are created or modified by the render job.
  2. Make an unsaved edit in Workflow/Presentation, leave to Export (confirm discard guard), render; inspect the run's `resolved-project.json`/hash vs saved file to confirm saved content was used.
  3. After a successful render, edit and save the project; return to Export and inspect stale/match status; render again and confirm new run/hash.
  4. Pre-create a verification report and recording artifacts; render and confirm they remain untouched; confirm Export does not show verification results as render preflight or claim recording reuse.
  5. Inspect UI copy explaining render captures fresh and does not require/reuse a recording or verification report.
- **Expected result:** Render job/report outputs stay within the fresh run directory (plus existing engine `narration/plan.json` side effect for managed narration); no verification report is produced or required and existing verification/recording files are unchanged; render always uses the saved project file (unsaved drafts never run); `projectSha256` captured at start drives `matchesCurrentProject`/stale state accurately across edits and rerenders; UI never presents recording availability/status or verification results as render readiness, and static copy truthfully explains the separation; rerender writes a new run directory and never edits the previous run.
- **Classification:** A. Automated, B. Manual, C. Integrated
- **Status:** Planned
- **Evidence:** Existing engine/service behavior: `vouchreel/cli.py:86-140` (`render_project` reloads project path, no verification/recording calls), `vouchreel/app/verification.py:230-236` (saved-file reload pattern), `vouchreel/app/runtime.py` (project session), `vouchreel/render.py` (writer locations), `vouchreel/app/api.py` routes; planned (not yet written/executed): `tests/test_app_render.py` (worker uses saved path; staleness after saved edit; no writes outside run dir; existing files untouched), source audit; manual dirty-guard/integrated flow. **Automation gap:** UI copy/dirty-guard interaction is manual (L-01, L-04).

**Proposed GUI-05 case summary (not applied to the master checklist):** 8 cases — A. Automated: 8, B. Manual: 8, C. Integrated: 6 (multiple classifications allowed; total master counts would change from 57 to 60 if these replace the 5 provisional cases). All remain `Planned`.

---

## 10. Sliced Implementation Plan (Proposed — Awaiting Approval)

**Principles.** Each slice is independently testable with focused backend tests or frontend checks; no real browser/FFmpeg in automated tests (use injected runners/opener/preflight); keep CLI and existing tests green; no new dependencies; do not expose unsupported capabilities; rebuild the bundled frontend (`vouchreel/app/static/`) only when frontend changes land. Do not start implementation until D5-01..D5-09 decisions (especially D5-02 stage hook, D5-03 preview transport, D5-06 open-folder, D5-07 label) are approved.

### Slice GUI-05.1 — Render job service, fresh run directories, manifest and read model (backend)

- **Objective:** Render the saved project as a tracked job into a fresh run directory and expose a truthful latest-run read model.
- **Files (proposed):**
  - New `vouchreel/app/rendering.py` — `RenderService` (`latest`, `start_run`, `_allocate_run_dir`, `_execute`, latest scan, manifest write/read, error mapping, injectable `runner`), lazy default runner wrapping `..cli.render_project` with `write_resolved_project=True` + `report.json` write.
  - Edit `vouchreel/app/runtime.py` — instantiate `RenderService`, add injectable `render_runner`; expose `application.render`.
  - Edit `vouchreel/app/api.py` — `POST /api/projects/render/run` (start) and `GET /api/projects/render` (latest read model; active job/progress minimal state).
  - New `tests/test_app_render.py` — service/API tests with fake render runners (no real browser/FFmpeg) covering: requires open project; fresh unique run directory per attempt and non-reuse; job lifecycle succeeded/failed/cancellable false; terminal manifest written atomically after failure/success; read-back of latest run with relative paths; `report.json`/evidence → output facts mapping (using fake engine-written files); staleness via saved project edit; concurrent run refused; safe failure message; corrupt/malformed manifest/read handling; CLI runner wrapper writes `report.json`/passes flags (stubbed `render_project`).
- **Dependencies:** Existing `VerificationService`/`JobManager` patterns; no GUI-04 code change required (B2/B3/B4 are implemented fresh in this stack; verification's service is a blueprint, not a shared runner module).
- **Verification gate:** `python -m pytest tests/test_app_render.py tests/test_app_jobs.py tests/test_app_api.py tests/test_app_verification.py -q`; no frontend changes in this slice.
- **Exit criteria:** A render can be started/observed via API with a fake runner; read model returns safe, accurate run facts and staleness; failures never present as success; no real long-running tool needed for tests.

### Slice GUI-05.2 — Preflight, typed artifacts and open-folder (backend)

- **Objective:** Provide real read-only preflight, secure project-scoped artifact delivery, and explicit open-folder action.
- **Files (proposed):**
  - Edit `vouchreel/app/rendering.py` — `preflight()` (default doctor render checks + managed narration read-only state/preflight; lock; injectable runner), `artifact_descriptor(run_id, key)` with typed allow-list + containment, `open_folder(run_id)` with injectable opener/default Windows `os.startfile`.
  - Edit `vouchreel/app/api.py` — `GET /api/projects/render/preflight`; `GET /api/projects/render/runs/{runId}/artifacts/{key}` with auth/host/origin preserved, binary/text streaming response branch, content types, `HEAD` + single `Range` support, no-store/security headers; `POST /api/projects/render/open-folder`. Keep JSON error responses safe. Extend `CONTENT_TYPES`/artifact type map (mp4/srt/log/ass as needed) without changing static serving behavior unexpectedly.
  - Edit `vouchreel/app/runtime.py` — injectable `render_preflight_runner`, `render_folder_opener`; defaults lazy-import `..doctor`, `..narration_alignment`, `..narration_script`.
  - Edit `tests/test_app_render.py` (or add focused test module) — preflight injection/statuses/narration states/refresh/no-project; artifact auth/traversal/unknown key/cross-project/containment/headers/range/head; open-folder injected opener/explicit validation/unsupported platform; CSP unchanged assertion; safe errors.
- **Dependencies:** GUI-05.1 (run discovery/read model); existing `doctor.run_checks`, narration preflight functions, `api.py` security.
- **Verification gate:** focused pytest `tests/test_app_render.py tests/test_app_api.py tests/test_doctor.py tests/test_narration_script.py tests/test_narration_alignment.py -q`; existing API security tests must stay green.
- **Exit criteria:** Preflight, artifacts and open-folder are secure, typed, testable without real tools; no arbitrary path access; CSP/auth baseline unchanged.

### Slice GUI-05.3 — Truthful stage/capture progress instrumentation

- **Objective:** Emit and serve real stage boundaries and capture step counts for active render jobs, without fabrication.
- **Decision gate:** Approve D5-02 (additive `FFmpegRenderer(on_stage=None)`) and D5-04 preflight scope before coding; if D5-02 is declined, implement only the truthful 4-stage ladder and skip engine edits.
- **Files (proposed):**
  - If Option A approved: edit `vouchreel/render.py` — add optional `on_stage` init param to `FFmpegRenderer`, emit `"compose"` at render start and `"encode"` before first `run_ffmpeg`; default `None` keeps CLI identical. Add focused unit test (e.g., in `tests/test_app_render.py` or existing render tests) verifying emission order without real FFmpeg (monkeypatch `run_ffmpeg`/stages) and default behavior unchanged.
  - Edit `vouchreel/app/rendering.py` — default runner wraps capture provider/renderer to emit `preflight`, `capture`, `validate` (+ compose/encode from callback); stage progress state per active job; tolerant events tailer for `Step N/M`; read model `progress` in `GET /api/projects/render`; cleanup on terminal; no percentage.
  - Edit `vouchreel/app/api.py` — read model already returned by `GET /api/projects/render`; no new route.
  - Edit `tests/test_app_render.py` — progress read model with fake event file (partial/malformed lines, counts, complete/failure), stage transition unit tests, wrapper behavior with fake capture/renderer; ensure capture counts never exceed total; active progress only for matching project.
- **Dependencies:** GUI-05.1, GUI-05.2.
- **Verification gate:** focused pytest (`tests/test_app_render.py`, relevant render/orchestration tests such as `tests/test_orchestration.py`, `tests/test_contracts.py`); CLI render tests unchanged.
- **Exit criteria:** Live read model reports only emitted stages and real event-derived capture counts; no fake stages/percentages; CLI behavior unchanged.

### Slice GUI-05.4 — Export Workspace UI, helpers, section enablement and packaged check

- **Objective:** Deliver the user-facing Export Workspace over the tested backend APIs.
- **Files (proposed):**
  - New `frontend/src/screens/ExportEditor.tsx`; new `frontend/src/screens/renderPresentation.ts`; edit `frontend/src/Workspace.tsx` (enable `export`, render `ExportEditor`, keep label/id); edit `frontend/src/api.ts` (render/preflight/artifact fetch/open-folder helpers incl. authenticated Blob/text fetch); edit `frontend/src/types.ts` (render types; align `JobSummary` with backend timestamps/cancellable); edit `frontend/src/styles.css` (styles/responsive).
  - New `frontend/scripts/renderPresentation.checks.ts`, `frontend/scripts/check-render-presentation.mjs`; edit `frontend/package.json` (`check:render-presentation`).
  - Rebuild frontend assets into `vouchreel/app/static/` (`npm run build`).
  - Manual packaged acceptance preparation (no screenshots committed): update `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` §7 with refined cases/counts/limitations **after** implementation as part of handoff (separate from this reconnaissance); implementation report under `docs/milestones/` per practice.
- **Dependencies:** GUI-05.1–05.3 backend routes/read models.
- **Verification gate:** `cd frontend && npm run check:render-presentation && npm run check:layout-utilities && npm run build`; focused backend tests from prior slices; manual packaged Windows test: real render playback/seek in WebView2, preflight states, stage/capture display, failure panel, artifact viewer, open-folder Explorer, stale badge, navigation/reattach, narrow-width layout (1480 -> ~760), no horizontal overflow, no page errors, CSP intact.
- **Exit criteria:** Export section enabled; primary journey works end-to-end on a disposable project; all refined GUI-05 cases have evidence or documented manual results; known limitations disclosed; no unsupported controls.

### File-touch map summary (proposed)

| Area | Files |
|---|---|
| Backend service | `vouchreel/app/rendering.py` (new), `vouchreel/app/runtime.py`, `vouchreel/app/api.py` |
| Engine (only if D5-02 Option A) | `vouchreel/render.py` (`FFmpegRenderer(on_stage=None)` optional callback only) |
| Frontend | `frontend/src/screens/ExportEditor.tsx` (new), `renderPresentation.ts` (new), `Workspace.tsx`, `api.ts`, `types.ts`, `styles.css` |
| Frontend checks | `frontend/scripts/renderPresentation.checks.ts` (new), `check-render-presentation.mjs` (new), `frontend/package.json` |
| Tests | `tests/test_app_render.py` (new), plus optional focused stage test if engine hook approved |
| Built assets | `vouchreel/app/static/` (rebuilt via `npm run build` when frontend slice lands) |
| Docs (after implementation, not now) | `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` §7/§12/§13 refinements; GUI-05 implementation/acceptance report under `docs/milestones/` |

### Sequence and approval gates

1. Approve this reconnaissance and decisions D5-01..D5-09, especially D5-02 (5-stage callback vs 4-stage fallback), D5-03 (blob preview + Range), D5-04 (preflight subset), D5-06 (open-folder), D5-07 (keep label).
2. Implement GUI-05.1 and run its focused pytest gate.
3. Implement GUI-05.2 and run security/preflight focused tests.
4. Decide/implement GUI-05.3 stage instrumentation and progress tests.
5. Implement GUI-05.4 UI, run Node checks/build, execute packaged manual/WebView2 acceptance, then update checklist/implementation notes.
6. Report test evidence honestly; do not mark master checklist cases Passed until executed with recorded evidence (all GUI-05 cases remain Planned until then).

---

## Appendix A — Key Source References [Verified]

| Topic | Location |
|---|---|
| Render pipeline, preflight, empty-dir enforcement, evidence | `vouchreel/cli.py:86-140`; CLI render `cli.py:323-369` |
| Capture artifacts, failure.png, events | `vouchreel/browser.py:885-928`, `vouchreel/events.py` |
| Renderer stages/encoding/validate | `vouchreel/render.py:41, 94-103, 697, 792-988, 991-1007`; `vouchreel/camera.py:18` |
| Managed narration preflight and approval | `vouchreel/narration_alignment.py:559-633, 774-781`; `vouchreel/narration_script.py:613, 824, 942+` |
| Doctor diagnostics | `vouchreel/doctor.py:37-41, 181-455, 681-843` (`ffmpeg_checks` 181, `browser_diagnostic` 330, `font_diagnostic` 384, `tts_diagnostics` 681, `run_checks` 836-844) |
| Job model / manager | `vouchreel/app/jobs.py` (in-memory; `to_dict` includes timestamps/cancellable) |
| Verification service blueprints | `vouchreel/app/verification.py:52-254` |
| Local API security, routes, static/CSP | `vouchreel/app/api.py:1-235, 291-370` |
| App runtime/dialogs | `vouchreel/app/runtime.py:18-96`; `vouchreel/app/__main__.py`; `vouchreel/app/desktop.py` |
| Errors | `vouchreel/app/errors.py` |
| Workspace sections / Upcoming / copy path | `frontend/src/screens/Workspace.tsx:20-27, 100-109, 252, 418-443`; Overview copy path |
| App navigation/dirty guard | `frontend/src/App.tsx:21-105, 243-270, 333-347` |
| API client/types | `frontend/src/api.ts`; `frontend/src/types.ts` |
| Verification polling pattern/helpers/checks | `frontend/src/screens/VerificationEditor.tsx:80-291`; `frontend/src/screens/verificationPresentation.ts`; `frontend/scripts/verificationPresentation.checks.ts`; `check-verification-presentation.mjs` |
| Existing acceptance/limitations | `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` §7, §12–§13 (L-01..L-12) |

## Appendix B — Existing Tests Referenced (not GUI-05 acceptance)

- Engine/pipeline: `tests/test_cli.py`, `tests/test_orchestration.py` (render CLI/empty directory/provider delegation/evidence), `tests/test_contracts.py`, `tests/test_core.py`, `tests/test_browser.py` (keyframes/failure.png/events), `tests/test_audio_render.py`, `tests/test_narration_script.py`, `tests/test_narration_alignment.py`, `tests/test_narration.py`, `tests/test_narration_synthesis.py`, `tests/test_doctor.py`.
- App/backend patterns: `tests/test_app_api.py` (auth/origin/host/error shape/static traversal/project endpoints), `tests/test_app_jobs.py`, `tests/test_app_verification.py` (job/read-back/stale/invalid/concurrent), `tests/test_app_projects.py`, `tests/test_app_persistence.py`.
- Frontend pure checks: `frontend/scripts/*.checks.ts` and `package.json` scripts; no UI/browser automation exists.

*End of GUI-05 reconnaissance. No implementation has been performed; awaiting approval.*
