# Vouchreel GUI-02 — Workspace Architecture & Reconnaissance

**Status:** Read-only reconnaissance and design planning. No application source, backend behaviour, project schema, API contract, dependency, test or GUI-01 component was modified by this milestone.
**Milestone:** GUI-02 (reconnaissance for the remaining six workspaces)
**Branch:** `feature/build_GUI`
**Repository state inspected:** `2610d83` (merge of `1f097da "Implemented GUI Pass I"`), working tree clean
**Date:** 2026-12-31
**Scope:** Establish, from the actual repository, what each remaining workspace can be built on, what must be added, and the safest order in which to implement it.

**Verification legend**

- **[Verified]** — read directly from the repository at the commit above.
- **[Proposed]** — recommendation of this reconnaissance; not implemented.
- **[Blocked]** — explicitly not backed by any existing capability; must not be simulated.

---

## 1. Executive Summary

**Verified.** GUI-01 Pass 1 delivered a React + TypeScript frontend (`frontend/src`, 5 source screens/modules plus a 1 987-line design-system stylesheet) served as static assets by a loopback-only authenticated Python HTTP API (`vouchreel/app/api.py`) inside a pywebview/WebView2 window (`vouchreel/app/desktop.py`). The workspace shell already declares the six remaining workspaces as disabled navigation entries (`frontend/src/screens/Workspace.tsx:31-101`); every one of them currently renders the honest `Upcoming` placeholder (`Workspace.tsx:335`). **No workspace has any implementation yet.**

**Verified.** The engine behind every workspace already exists and is mature: passive browser recording (`recording.py`), candidate-workflow aggregation and editing (`candidates.py`), the strict project model (`config.py`), narration scripting/approval/synthesis (`narration_script.py`, `narration.py`), narration timing/alignment (`narration_alignment.py`, `audio.py`, `audio_probe.py`), verification reporting (`verification.py`), and the FFmpeg render pipeline (`render.py`, `browser.py`). What is missing is consistently **the application boundary**: the local API exposes 11 routes, all of them project-lifecycle or jobs-read (`api.py:153-194`), and the in-memory `JobManager` (`app/jobs.py`) has **no worker, no create endpoint and no cancellation endpoint**.

**Verified critical constraints that shape every slice**

1. The API is JSON-only and has **no binary/media endpoint**; the static handler serves only the bundled frontend, and the CSP restricts `img-src`/`media-src` to `'self' blob: data:` (`api.py:320-324`). No workspace can display an image, play audio or play video until a project-scoped artifact endpoint exists.
2. `ProjectDetail` (`app/projects.py:251-291`) is a thin read model. It omits `cues`, `annotations`, `pause`, `transition`, `highlight`, `keyframe`, `observe`, `visuals`, `audio`, `capture`, branding font fields, and per-step assertion detail. Every editor needs a richer read model.
3. The persistence primitive for editing **already exists** and is path-preserving and atomic: `app.persistence.update_project_document(path, patch)` (`persistence.py:160-183`). It is simply **not exposed by any route**.
4. Long-running engine calls are synchronous and block (Playwright sync API, `subprocess.run` in `render.run_ffmpeg`). GUI use requires a worker-thread job runner; none exists.
5. `narration/plan.json` (per-segment absolute `start_s`/`end_s`, scene windows, slack, overflow status) is only produced by a capture — `render_project` or `narration preview`. It does not exist for a project that has never been rendered or previewed.

**Recommendation [Proposed].** Implement the remaining work as **six bounded workspace slices** in the order **Workflow Editor → Presentation Editor → Verification → Render/Export → Narration Studio → Recording Studio**, carrying three shared platform increments with the first slice that needs each (a project-document read/write API, a job runner, and a project-scoped artifact endpoint). Start with the **Workflow Editor** because it owns the data contract every other workspace reads, its persistence primitive already exists, and it involves no browser, no media and no worker threads — the smallest possible change that makes the first two Milestones of Vouchreel actually usable on the project GUI-01 already creates.

**Anti-fabrication stance [Verified basis].** Vouchreel has **no camera capture, no microphone capture, no audio-device enumeration, no screen recording, no waveform data, no video frame-grab preview, and no render-progress telemetry**. The "Recording Studio" is a passive browser-interaction recorder, not a video studio. Visual designs in this document are limited to what the repository can actually produce.

---

## 2. Existing GUI Foundation

### 2.1 Frontend inventory [Verified]

| File | Lines | Role |
|---|---:|---|
| `frontend/src/App.tsx` | 244 | View state machine (`loading \| dashboard \| create \| workspace`), sidebar shell, active project session, section rail |
| `frontend/src/screens/Dashboard.tsx` | — | Dashboard, recent projects, error handling |
| `frontend/src/screens/CreateProject.tsx` | ~150 | Project name/parent form with live preview validation |
| `frontend/src/screens/Workspace.tsx` | 360 | Workspace chrome, breadcrumb, Overview section, `Upcoming` placeholder, section registry |
| `frontend/src/api.ts` | 115 | `call<T>()` fetch wrapper (bearer token + JSON), `ApiError`, `errorMessage`, `api` object |
| `frontend/src/types.ts` | 57 | `AppInfo`, `RecentProject`, `WorkflowStep`, `ProjectDetail`, `ProjectPreview`, `JobSummary` |
| `frontend/src/icons.tsx` | 168 | 25-icon `IconName` union + inline SVG `Icon` + `BrandMark` |
| `frontend/src/styles.css` | 1 987 | Full design system (tokens, shell, cards, chips, forms, responsive) |

Build: `cd frontend && npm run build` → `tsc --noEmit && vite build`, output to `vouchreel/app/static` (`frontend/vite.config.ts:12-15`). The built assets are shipped via `[tool.setuptools.package-data] "vouchreel.app" = ["static/*", "static/assets/*"]` (`pyproject.toml`).

### 2.2 Established design system tokens [Verified] (`styles.css:3-38`)

```
--bg #050b12   --bg-elev #0a141f   --panel rgba(13,22,32,.86)   --panel-solid #0d1620
--navy-1 #071019  --navy-2 #0b1723  --navy-3 #101e2c
--accent #4fe8b8  --accent-strong #2ed9a3  --cyan #38d6f5  --blue #5b8cff  --accent-soft
--amber #ffb86b  --danger #ff8a8a  --sky #7cc7ff  --violet #c3a6ff
--line / --line-strong / --text #f2f7fa / --muted #9db2c1 / --dim #647b8a
--font-display / --font-ui  "Plus Jakarta Sans" → Segoe UI Variable Text → system-ui
--font-mono  "Cascadia Code", Consolas
--radius 18px  --radius-sm 12px  --ease cubic-bezier(0.22,0.61,0.36,1)
```

Typography "Plus Jakarta Sans" is loaded from Google Fonts in `frontend/index.html` (audit finding **F-01**, CDN dependency — unchanged by this milestone).

### 2.3 Reusable component classes already defined [Verified] (`styles.css`)

Buttons `.btn`, `.btn-primary`, `.btn-ghost`, `.btn-quiet`, `.btn-small`, `.btn-block`, `.icon-btn`, `.link-btn`;
surfaces `.card`, `.card-head`, `.card-kicker`, `.card-sub`, `.card-foot`, `.glass`;
status `.chip`, `.chip-accent`, `.chip-warn`, `.pill`, `.status-dot`, `.mini-tag`, `.mini-tag-accent`, `.action-badge .tone-*`;
layout `.page`, `.app-shell`, `.shell-main`, `.sidebar`, `.nav-item`, `.nav-group-label`, `.workspace-top`, `.workspace-content`, `.overview-grid`, `.overview-side`, `.stat-row`, `.stat-card`;
forms `.input`, `.input-lg`, `.field`, `.field-help`, `.input-group`, `.form`, `.form-actions`, `.problem-list`, `.alert`, `.alert-error`;
banners `.eyebrow`, `.eyebrow-rule`, `.eyebrow-center`, `.upcoming-panel`, `.upcoming-mark`, `.upcoming-note`, `.boot-screen`, `.boot-card`;
workflow list `.workflow-list`, `.workflow-row`, `.workflow-index`, `.workflow-copy`, `.workflow-selector`, `.workflow-caption`, `.workflow-flags`.

Responsive breakpoints at `max-width: 1180px`, `980px`, `640px` (`styles.css:1561,1579,2201,2217,2268`) plus `prefers-reduced-motion` (`:1549`).

### 2.4 Shell and navigation contract [Verified]

- `App.tsx:12` view union `loading | dashboard | create | workspace`.
- `App.tsx:138-224` `shell()` renders the persistent sidebar, active-project card and the `workspaceSections` rail; the rail item is marked `is-future` with a `lock` icon while `enabled === false` (`App.tsx:183-194`).
- `Workspace.tsx:12-19` `SectionId = "overview" | "recording" | "workflow" | "narration" | "preview" | "verification" | "export"`.
- `Workspace.tsx:31-101` `workspaceSections` already names every remaining workspace with its eyebrow copy, icon and `enabled: false` — **the section IDs and labels are therefore already the navigation contract** and must be preserved. (The labels are "Recording Studio", "Workflow Editor", "Narration Studio", "Presentation Preview", "Verification", "Export Workspace".)
- `Workspace.tsx:142-157` renders the shared top bar: breadcrumbs (Dashboard › project › current section), a "Valid project" chip and the YAML filename.
- `Workspace.tsx:119` receives `busy` (currently unused; audit finding **F-04**).

### 2.5 Frontend API contract [Verified]

`api.ts` has three arguments: bearer token from `window.__VOUCHREEL_BOOTSTRAP__` (injected into `index.html` by `api.py:296-307`) or from a `?api=`/`?token=` query (dev mode). Endpoints:

```
GET  /api/app/info
GET  /api/jobs
GET  /api/jobs/{id}
GET  /api/projects/recent
GET  /api/projects/current
POST /api/projects/preview
POST /api/projects/create
POST /api/projects/open
POST /api/projects/close
POST /api/dialogs/folder
POST /api/dialogs/project
```

There is **no** endpoint for: saving the project, reading the filesystem, reading project artifacts, reading reports, starting a job, cancelling a job, or streaming progress. There is no WebSocket or SSE channel [Verified].

### 2.6 Desktop shell and security envelope [Verified]

- `desktop.py:30-65` — pywebview, `gui="edgechromium"` (WebView2), 1480×940, minimum 960×640, `background_color="#080D12"`. File dialogs are injected into `Application.configure_dialogs` and fall back to tkinter (`dialogs.py`).
- `api.py:30` `MAX_BODY_BYTES = 1_000_000`; POST/PUT must be `Content-Type: application/json` (`:207-210`); every `/api/*` request requires a bearer token verified with `hmac.compare_digest` (`:141-147`); `Host` and `Origin` are allow-listed to the bound loopback port (`:127-139`, `:366-374`).
- `api.py:320-324` static CSP: `default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'`.
- `api.py:271-329` static serving is confined to `static_dir` by `Path.resolve()` + `relative_to` containment. **It cannot serve arbitrary project files.**
- `api.py:250-259` only JSON responses exist (`_send_json`); there is no streaming or range handling.

---

## 3. Current Architecture Assessment

### 3.1 Layered picture [Verified]

```
┌───────────────────────────────────────────────────────────────────────────┐
│  WebView2 (pywebview)  ──  React + TS  (frontend/src)                    │
│      App shell · sidebar rail · screens/*.tsx · styles.css design tokens  │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │  fetch(JSON) + Bearer token   (api.ts)
┌───────────────────────────────▼───────────────────────────────────────────┐
│  vouchreel/app/api.py        LocalApiServer (127.0.0.1, ephemeral port)   │
│      _route_api  ──  11 fixed JSON routes, no media, no streaming         │
├───────────────────────────────────────────────────────────────────────────┤
│  vouchreel/app/  service layer (GUI-01)                                  │
│    runtime.Application  ── token, jobs(JobManager), projects(ProjectService)
│    projects.ProjectService ── recent list, session, ProjectDetail read model
│    persistence.py           ── path-preserving atomic YAML write (UNUSED BY API)
│    jobs.JobManager          ── in-memory Job state machine (NO WORKERS)
│    errors.py                ── AppError / ValidationError / NotFound / Conflict
│    dialogs.py · desktop.py  ── file pickers, pywebview shell
└───────────────────────────────┬───────────────────────────────────────────┘
                                │  direct Python calls (to be wired)
┌───────────────────────────────▼───────────────────────────────────────────┐
│  vouchreel/ engine                                                       │
│  config · recording · candidates · narration · narration_script ·         │
│  narration_alignment · audio · audio_probe · verification · render ·      │
│  browser · camera · annotations · effects · outcomes · events · doctor ·   │
│  providers · tts · tts_sherpa · interfaces · cli (orchestration fns)      │
└───────────────────────────────────────────────────────────────────────────┘
```

### 3.2 What exists vs. what is reachable from the GUI [Verified]

| Layer | Status today | Consequence for GUI-02 |
|---|---|---|
| Engine logic | Complete for all six workspaces | Reuse; do not re-implement |
| Persistence for edits | `update_project_document` exists | **Expose it**, do not write a second writer |
| Read models | Only `ProjectDetail` | Every workspace needs an augmented read model |
| Job/worker execution | `JobManager` state machine only | Needs a worker thread, routes and cancellation |
| Artifact access (images/audio/video) | None | Needs a project-scoped endpoint; CSP already permits `'self'` |
| Structured errors | `AppError` families exist | Keep using them; map engine exceptions at the service boundary |
| Progress reporting | None | Must be built incrementally; never simulated |

### 3.3 Engine-to-workspace map [Verified]

| Workspace | Primary engine modules | Key entry points |
|---|---|---|
| Recording Studio | `recording.py`, `candidates.py`, `events.py` | `RecordingSession`, `aggregate_log`, `CandidateWorkflow`, `candidate_workflow_to_project` |
| Workflow Editor | `config.py`, `app/persistence.py` | `load_project`, `update_project_document`, `Action`/`Assertion`/`CaptionCue`/`Annotation` |
| Presentation Editor | `config.py`, `camera.py`, `annotations.py`, `render.py` (planning) | `Action.zoom/transition/pause/cues/annotations`, `Visuals`, `scenes_from`, `hold_scenes`, `plan_captions`, `plan_annotations`, `diagnose` |
| Narration Studio | `narration_script.py`, `narration.py`, `narration_alignment.py`, `audio_probe.py`, `tts.py`, `tts_sherpa.py` | `draft_project_script`, `review_script`, `approve_script`, `check_approval`, `synthesize_project`, `import_audio`, `build_managed_plan`, `preview_narration`, `probe_audio` |
| Verification | `verification.py`, `browser.py` | `PlaywrightCapture(verification=True)`, `build_verification_report`, `write_verification_report` |
| Render / Export | `render.py`, `browser.py`, `cli.render_project` | `FFmpegRenderer.render`, `validate_output`, `render_project`, `doctor.run_checks` |

### 3.4 Engine boundaries worth knowing before planning [Verified]

- **Playwright sync API** (`recording.py:193`, `browser.py:889/934/1006`) is bound to the thread that created it. All capture/recording work must run on a dedicated worker thread, never on the HTTP handler thread.
- **`render.run_ffmpeg`** uses `subprocess.run(..., capture_output=True)` and returns only the log text (`render.py:93-101`). It offers **no progress and no process handle** — cancellation and stage progress are not available without an additive change.
- **`cli.render_project`** refuses a non-empty output directory (`cli.py:111-112`) and writes `report.json` only in the CLI command body (`cli.py:366`), not in the function. A GUI render service must create a fresh run directory and write its own report if parity is wanted.
- **`cli.verify_project`** likewise requires an empty output directory (`cli.py:165-166`).
- **`load_project`** absolutises relative asset paths in memory (`config.py:178-188`). Any editor that naively dumps a loaded `Project` would persist absolute paths — `persistence.update_project_document` exists precisely to avoid this and must be used instead.
- **Approval is hash-bound** to script speech content and workflow identity (`narration_script.py:721-791`, `check_approval:942`) — any edit to narration text or to the workflow invalidates approval. The GUI must surface staleness explicitly rather than silently re-approving.

---

## 4. Recording Studio Reconnaissance

### 4.1 What "recording" actually is [Verified]

`vouchreel/recording.py` implements **passive observation of a user-driven browser session** — not screen or camera capture.

| Fact | Evidence |
|---|---|
| Launches a *visible* Chromium via `sync_playwright` | `recording.py:193-197` |
| Injects a passive DOM observer (`click`, `change`, `blur`, main-frame navigation) | `recording.py:53-130` (OBSERVER_SCRIPT) |
| Writes timestamped `events.jsonl` via `EventLog` | `recording.py:212-213` |
| Emits `recording_started`, `recording_stopped`, `interaction_clicked`, `interaction_text_entered`, `interaction_selected`, `interaction_navigated` | `recording.py:31-38`, `:327-372` |
| Configurable: `start_url`, `headless`, `browser_channel`, `timeout_ms`, `viewport_width/height`, `max_text` | `recording.py:145-164`, defaults `:44-47` |
| Stop is driven by a polling loop (`wait_for_interactions` sleeps 500 ms) | `recording.py:237-239`, `cli.py:461-465` |
| Privacy: `descriptor()` suppresses sensitive values; values deduplicated; no passwords | `recording.py:332-349`, `browser.descriptor` |
| Recording sessions are **not** persisted in the app layer | no `app/` module references `recording.py` |

### 4.2 Explicit capability absences [Blocked — do not simulate]

| Imagined capability | Status |
|---|---|
| Camera / webcam preview | **[Blocked]** — no camera API anywhere in the repo |
| Microphone capture / audio input | **[Blocked]** — no audio input, no device enumeration |
| Audio input level meters | **[Blocked]** — no audio stream exists to meter |
| Screen / video capture of the desktop | **[Blocked]** — only the target browser's interaction log is produced |
| Device selection list | **[Blocked]** — the only device-like choice is `browser_channel` (`chrome`, etc.), a string in `Project` |

**Consequence.** The visual direction requested ("camera preview, live audio meters") is not achievable from existing capabilities and must not be built. The truthful, *distinctive* Recording Studio is a **session console**: recording state, elapsed time, the live interaction feed and the candidate-review surface.

### 4.3 What a Recording Studio *can* truthfully show [Verified data sources]

| Element | Data source | Class |
|---|---|---|
| Session state (pending/running/stopped/failed) | `Job.state`/`message` (`app/jobs.py:38-69`) | ADAPTABLE |
| Elapsed timer | `Job.createdAt`/`startedAt`/`finishedAt` (already serialized, `jobs.py:55-69`) | ADAPTABLE |
| Launcher configuration (URL, browser channel, viewport, max text) | `RecordingSession` constructor arguments | EXISTING |
| Live interaction feed | growth of `events.jsonl` via `read_events` (`events.py:45`) | EXTENSION REQUIRED |
| Per-step candidate list with readiness, confidence, reasons | `CandidateWorkflow.to_dict()` (`candidates.py:278`), `classify_step`, `validation_errors` | ADAPTABLE |
| Candidate editing (selector/value/url/action, reorder, remove, resolve) | `CandidateWorkflow` methods (`candidates.py:196-271`) | ADAPTABLE |
| Convert reviewed candidates into a project | `candidate_workflow_to_project` + `ProjectMetadata` (`candidates.py:541`) | ADAPTABLE |
| Session history | none persisted | NEW FEATURE (out of scope until asked) |

### 4.4 Critical constraints for a recording slice [Verified]

- `RecordingSession.stop()` must be called from the same worker thread that started Playwright. `RecordingSession` is **not** safe to start/stop across threads.
- `RecordingSession` refuses a pre-existing output directory (`cli.record` guards this; `RecordingSession.start` creates the directory). The GUI must allocate a fresh session directory per recording.
- There is **no persistence layer for reviewed candidates**. `CandidateWorkflow` edits live in memory only; if the window reloads, the review is lost. Any recording slice must decide whether to persist the candidate workflow as a JSON sidecar or convert to a project directly (see §18).

### 4.5 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│  RECORDING STUDIO                    ● ● ●  00:01:42   [■ Stop recording] │
├─────────────────────────────┬─────────────────────────────────────────────┤
│ LAUNCH CONFIG (pre-start)   │  LIVE SESSION FEED                          │
│  URL · Browser channel      │   • 00:00:03  interaction_clicked  #submit  │
│  Viewport · Max text        │   • 00:00:07  interaction_text_entered …    │
│  [Start recording]          │  (auto-scroll; elapsed timer; pulse badge)  │
├─────────────────────────────┴─────────────────────────────────────────────┤
│  REVIEW RECORDING →  candidate steps (action badge, selector, readiness)   │
│  editable selectors / reorder / resolve → [Generate project]               │
└───────────────────────────────────────────────────────────────────────────┘
```

The honest signature element is the **live session feed + timer**, not a fake camera.

---

## 5. Narration Studio Reconnaissance

### 5.1 Existing narration architecture [Verified]

Three cooperating sidecars live under `<project>/narration/`:

| Artifact | Model | Purpose |
|---|---|---|
| `script.yaml` | `NarrationScript` + `ScriptSegment` | one segment per workflow step |
| `approval.json` | `NarrationApproval` | hash-bound approval of script speech + workflow + TTS config |
| `audio.json` | `AudioManifest` + `AudioEntry` | one audio file per step with provenance & integrity |
| `plan.json` | plain dict (schema 1) | absolute timing plan (opening/body/closing/total + per segment) |
| `preview.m4a` | mix | optional audio-only preview |
| `step-NN/<file>` | audio | per-step synthesized or uploaded audio |
| `.staging/` | — | atomic staging for synthesis |

### 5.2 Models that a Narration Studio can render directly [Verified]

`ScriptSegment` (`narration_script.py:431-488`) carries: `id`, `step`, `text`, `status ∈ {ready, needs_review}`, `review_reasons[]`, `overflow ∈ {block, spill}`, `provenance {kind, generator, evidence[]}`, `uploaded_audio`.
`NarrationScript` (`:501`) carries `schema_version`, `generator {mode, name}`, `segments[]`.
`NarrationApproval` (`:531`) carries `approved_at`, `script_sha256`, `workflow_sha256`, `tts: TtsConfig`, `approval_sha256`.
`AudioEntry` (`narration.py:232-281`) carries `step`, `audio`, `audio_sha256`, `duration_s`, `source ∈ {generated, uploaded}`, `status ∈ {generated, cached, uploaded}`, `engine`, `provider_spec`, `voice`, `options`, `settings_sha256`, `text_sha256`, `synthesis_key`, `codec`, `sample_rate`, `channels`.
`plan.json` segments (`narration_alignment.py:520-541`) carry: `id`, `step`, `audio`, `duration_s`, `offset_s`, `start_s`, `end_s`, `scene_start_s`, `scene_end_s`, `available_s`, `slack_s`, `overflow_s`, `overflow_policy`, `overflow_allowed`, `status`, `errors[]`, `warnings[]` — **all in absolute seconds on the final video timeline**, with `timeline {opening_s, body_start_s, body_end_s, closing_s, total_s}` (`build_timeline:145-169`).
Status vocabulary: `fits`, `overflow_blocked`, `overflow_allowed`, `missing_audio`, `unapproved`, `stale_audio`, `probe_failed` (`narration_alignment.py:61-67`).

`AudioEntry.duration_s` plus `plan.json` are enough to draw **real** segment bars on a **real** timeline with a **real** playhead when the preview mix is played.

### 5.3 What requires new work

| Need | Class | Notes |
|---|---|---|
| Script editor (text per segment, status, reasons) | ADAPTABLE | models exist; `write_script`/`load_script` existed since AN-1 |
| Approval panel + staleness badge | ADAPTABLE | `check_approval`, `approval_blockers`, `approve_script`, `create_tts_config` |
| Voice list | ADAPTABLE (SAPI) / EXTENSION REQUIRED (sherpa) | `tts.list_sapi_voices` exists; sherpa only takes a numeric `speaker_id` with no enumerator |
| Draft from evidence | ADAPTABLE | `draft_project_script` |
| Import user script | ADAPTABLE | `import_user_script` / `parse_plain_text_script` |
| Import uploaded audio | ADAPTABLE | `import_audio` (needs a file picker endpoint + file path validation) |
| Synthesize | ADAPTABLE (long job) | `synthesize_project` is approval-gated, atomic, cached |
| Timeline / segment bars | ADAPTABLE | from `plan.json` when it exists |
| Audio playback | EXTENSION REQUIRED | needs a same-origin artifact endpoint (CSP already allows `'self'`) |
| **Waveform** | EXTENSION REQUIRED | no waveform data anywhere. A small FFmpeg peak-envelope extractor is feasible (FFmpeg is already a hard prerequisite), but it is **new backend work** and must not be faked with CSS bars. |
| Per-word timings | **[Blocked]** | no alignment data exists |
| Regenerate one segment | EXTENSION REQUIRED (small) | `synthesize_project` regenerates a whole manifest; a single-segment call is not exposed |

### 5.4 Timing-truth caveat [Verified]

`plan.json` is only written by `render_project` (`render.py:832-835`) and by `preview_narration` (`narration_alignment.py:840-841`). `preview_narration` requires a **timing-only Playwright capture** (`PlaywrightCapture(timing_only=True)`, `browser.py:930`), i.e. a slow browser pass. A Narration Studio that shows a timeline before any capture/render has **no real timing data** and must say so (e.g. "no timing plan yet — run Preview timing").

### 5.5 Audio manifest coherence [Verified]

`build_managed_plan` re-probes every file and compares hashes (`narration_alignment.py:429-471`). This is the source of truth for `stale_audio`/`probe_failed`. The studio should surface those statuses, never override them.

### 5.6 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│ NARRATION STUDIO      script ✓ approved · audio 4/5 · plan: fits          │
├─────────────────────────────┬─────────────────────────────────────────────┤
│ SCRIPT (per step)           │  TIMELINE (from narration/plan.json)       │
│  Step 03  [ready]           │  0 ─ opening ─ body ───────────── closing ─│
│  "Click the invitation…"    │     ▮▮▮ narration (start_s → end_s)        │
│  provenance · reasons       │     ▏scene window  ▏slack  ▏overflow       │
│  [Approve script]           │  PLAYHEAD ──────────────────▶ 00:42       │
├─────────────────────────────┼─────────────────────────────────────────────┤
│ AUDIO (waveform from peak data, if enabled)   [▶ play preview.m4a]         │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 6. Workflow Editor Reconnaissance

### 6.1 The model the editor edits [Verified]

`Project` (`config.py:149-164`): `url`, `browser_channel`, `headless`, `viewport_width/height`, `timeout_ms`, `branding`, `visuals`, `audio`, `context_selector`, `capture`, `opening`, `closing`, `workflow: list[Action]` (min length 1).

`Action` (`config.py:90-112`) and its validators:

| Field | Type / range | Note |
|---|---|---|
| `action` | `navigate \| click \| type \| scroll \| hover \| wait \| select` | `click/type/hover/select` require `selector`; `type/select` require `text` |
| `selector`, `text`, `url` | `str \| None` | |
| `caption`, `chapter` | `str` | |
| `cues` | `list[CaptionCue]` | timed captions (replaces caption when non-empty) |
| `annotations` | `list[Annotation]` | `text`, `placement`, `start`, `end`, `offset` — scene-relative |
| `pause` | `0..90`, default 3 | |
| `zoom` | `1.0..1.65` | |
| `transition` | `0.1..2`, optional | overrides `Visuals.transition` |
| `highlight` | `bool` | |
| `assertions` | `list[Assertion]` | `kind ∈ visible \| hidden \| text \| value \| url` |
| `keyframe` | `bool` | triggers a screenshot during a *render* capture |
| `observe` | `list[str]` | extra selectors observed around a step — **not a dependency** |
| `narration` | `str \| None` | path to audio file |
| `narration_offset` | `0..30` | |

Plus project-level: `Branding` (`name`, `accent`, `background`, `foreground`, `font`, `font_file`), `Card` (`eyebrow`, `title`, `subtitle`, `duration 2..20`), `Visuals` (`cursor`, `click_indicator`, `highlight`, `cursor_duration`, `transition`, `transition_style ∈ fade|cut`, `easing ∈ cosine|linear`, `camera_margin`, `camera_min_ratio`, `caption_max_lines`), `CaptureOptions` (`semantics ∈ none|labels|text`, `max_text`), `AudioOptions` (`background`, `background_volume`, `narration_volume`).

### 6.2 Is an interactive node graph justified? **No** [Verified]

- `workflow` is a **flat ordered list**. There is no dependency field, no DAG, no branching, no conditional, no parallel execution.
- The only cross-step reference is `observe: list[str]` (a list of extra selectors watched *around* a step) and `playhead`-free `keyframe: bool`.
- `Assertion` has no notion of a previous step; `outcome` verification is strictly per step (`verification.py:582`).
- Execution is strictly sequential (`browser.py:910-917`).

**Conclusion.** A node-and-edge dependency graph would be decorative fabrication. The correct visual is a **linear step pipeline**: an ordered vertical or horizontal chain of step nodes (action badge, index, caption, readiness), each selecting a **step inspector**. This is the same shape the existing `WorkflowStep` read model already implies, and it preserves Vouchreel's "everything is a sequence" semantics.

### 6.3 What is missing [Verified]

| Gap | Class |
|---|---|
| Full project read model (all Action fields, visuals, audio, capture, branding) | EXTENSION REQUIRED (read model) |
| Save route exposing `update_project_document` | EXTENSION REQUIRED (route only) |
| Per-step assertions detail and edit | ADAPTABLE (model exists) |
| Validation feedback per field | ADAPTABLE (Pydantic errors already surface via `ValidationError`) |
| Workflow snapshot for verification/render | ADAPTABLE |

### 6.4 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│ WORKFLOW EDITOR           12 steps · 4 assertions · valid · [Save]         │
├──────────────┬────────────────────────────┬───────────────────────────────┤
│ STEP PIPELINE│  STEP INSPECTOR            │  PROJECT PANEL                │
│ 01 ● click   │  Action · Selector · Text  │  Branding   Opening card      │
│ 02 ● navigate│  Caption / timed cues      │  Closing card  Visuals        │
│ 03 ● type    │  Annotations · Assertions  │  Audio · Capture              │
│ 04 …         │  Camera (zoom, transition) │  Advanced disclosure          │
│ + add step   │  Narration binding         │                               │
└──────────────┴────────────────────────────┴───────────────────────────────┘
```

---

## 7. Presentation Editor Reconnaissance

### 7.1 What "presentation" means in this codebase [Verified]

There is no separate presentation document. Presentation settings are fields on `Project`/`Action` (§6.1) and are *computed* into a scene/timing model at capture time:

- `Scene` (`render.py:143-153`): `start`, `end`, `caption`, `chapter`, `box`, `zoom`, `frame`, `cues`.
- `scenes_from(capture)` (`render.py:155-165`) derives scenes from `story_start`/`story_end` events; `hold_scenes` (`:167-177`) extends captions over the gap to the next scene (limit `HOLD_LIMIT = 0.75`).
- Caption planning: `plan_captions` (`render.py:336`), `plan_annotations` (`:419`), `export_subtitles` (`:473`, writes `captions.ass` and `walkthrough.srt`).
- Camera math: `camera.py` — `camera_shots`, `camera_keyframes`, `zoom_expressions`, `crop_rect`, `fit_zoom`.
- Annotation math: `annotations.py` — `annotation_windows`, `camera_state_at`, `crop_at`, `map_box_to_output`, `place_annotation`, `annotation_track`.
- Diagnostics: `render.diagnose` (`:592-691`) produces `visual-report.json` (caption/annotation overflow, warnings, notes, summary).
- Cards: `make_card` (Pillow) → `opening.png`, `closing.png`.
- Render composition stages: `opening.mp4`, `body.mp4`, `closing.mp4` → `walkthrough.mp4` (`render.py:856-985`).
- Transitions: `Visuals.transition_style` (`fade|cut`), `Visuals.transition` seconds, per-action `transition` override; `card_filter` (`render.py:697`).

### 7.2 What can a Presentation Editor show *before* a render? [Verified]

- Scene **definitions** come from the project (each step is one scene; `pause` determines its nominal length; `caption`/`cues` supply text; `zoom`/`transition` supply motion).
- But actual scene **timing** (`Scene.start`/`end`) only exists after a capture. Without a capture, the only timing values are nominal (`pause`, `Card.duration`).
- No images exist. `keyframes/step-NN.png` is written only when `action.keyframe === true` **during a render capture** (`browser.py:914-915`); a verification or timing capture writes no screenshots.
- No visual preview renderer exists as a service; the only "preview" that produces pixels is a full `render_project` (`FFmpegRenderer.render`).

**Consequence.** A storyboard of real thumbnails cannot be produced from existing data without a capture. A truthful Presentation Editor therefore:
1. Shows a **storyboard of scene cards driven by project data** (caption text, duration, zoom, transition) — not fake images;
2. Offers *"Use latest keyframes"* only if a render has already produced them;
3. Offers *"Preview timing"* as a job, whose result is the derived scene sequence;
4. Does not claim a video preview until the render is done (Render/Export workspace owns that surface).

### 7.3 What is missing [Verified]

| Need | Class |
|---|---|
| Scene-level timeline from actual timings | ADAPTABLE once a timing capture exists (`scenes_from` over events) |
| Storyboard cards (text, duration) | ADAPTABLE (project data) |
| Thumbnails | EXTENSION REQUIRED (frame-grab from the rendered MP4, or a `keyframe` capture pass) |
| Caption/annotation overflow diagnostics in the editor | ADAPTABLE (`diagnose` after a capture) |
| Full-size visual preview | ADAPTABLE only by playing the last rendered `walkthrough.mp4` through the artifact endpoint |

### 7.4 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│ PRESENTATION EDITOR      opening 5s · 12 scenes · closing 5s              │
├───────────────────────────────────────────────────────────────────────────┤
│ STORYBOARD  ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐                │
│             │SCENE 01│ │SCENE 02│ │SCENE 03│ │SCENE 04│  …              │
│             │ caption│ │ caption│ │ caption│ │ caption│                 │
│             │ 1.4s   │ │ 2.1s   │ │ 0.9s   │ │ 3.0s   │                 │
│             └────────┘ └────────┘ └────────┘ └────────┘                 │
├───────────────────────────────────────────────────────────────────────────┤
│ TIMELINE  opening ─▮─┮ scene bars ─………─ closing ─ ▶                        │
├───────────────────────────────────────────────────────────────────────────┤
│ SCENE INSPECTOR  caption/cues · annotation · zoom · transition · pause     │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 8. Verification Workspace Reconnaissance

### 8.1 The verification model is already rich and deterministic [Verified]

`build_verification_report(project, events, source=...)` (`verification.py:477-910`) returns:

```
{
  "schema": 1,
  "project": {"source", "url", "sha256"},
  "events": {"count", "capture_complete", "capture_meta"},
  "execution": {"stopped", "step", "error"},
  "summary": {
    "status": "PASS|FAIL|UNVERIFIED|OBSERVED|NOT_ASSERTED",
    "reason": "...",
    "has_assertions": bool,
    "steps":     {"total","passed","failed","unverified","observed"},
    "assertions":{"total","passed","failed","unverified"}
  },
  "steps": [
    {"step", "action", "status", "reason", "raw_status", "raw_reason",
     "assertions": [ {id, index, kind, status, reason, ...} ],
     "evidence": {"outcome_id", "contradictions", "unverified_changes",
                  "warnings", "stability", "url": {before, after},
                  "keyframe", "event_refs"}}
  ],
  "warnings": [...]
}
```

Report statuses are a closed vocabulary (`verification.py:34`): `PASS, FAIL, UNVERIFIED, OBSERVED, NOT_ASSERTED`.
Assertion statuses: `passed, failed, error, not_evaluated` (`outcomes.py:32`). Assertion reasons include `expectation_not_met`, `contradiction`, `evaluation_error`, `not_evaluated`, `observation_error`, `evidence_missing`, `step_not_run`, `step_incomplete`, `all_assertions_passed`, `no_assertions` (see `verification.py:789-821`).
Evidence-to-action relationship: `evidence.url.before/after`, `unverified_changes`, `contradictions`, `stability`, `event_refs[]` (index into the events array) and optional `keyframe`.

`cli.verify_project` (`cli.py:143-176`) runs `PlaywrightCapture(verification=True)` then `build_verification_report` then writes `verification-report.json`. It requires an **empty output directory** and performs **no rendering** and **no screenshots** (`browser._capture_verification` `:1002`).

### 8.2 What the workspace can truthfully show [Verified]

| Feature | Source | Class |
|---|---|---|
| Overall status + counts | `summary` | ADAPTABLE |
| Per-step matrix (step × status × assertion count) | `steps[].status` | ADAPTABLE |
| Pass/fail/unverified/observed indicators | `summary.steps` + `steps[].status` | ADAPTABLE |
| Assertion-level table | `steps[].assertions[]` | ADAPTABLE |
| Observations / discrepancy detail | `evidence.contradictions`, `unverified_changes`, `stability.unknown/stable/unstable` | ADAPTABLE |
| Evidence → action mapping | `evidence.outcome_id`, `event_refs`, `url.before/after` | ADAPTABLE |
| Warnings | `warnings[]` + `steps[].evidence.warnings[]` | ADAPTABLE |
| Execution stop state | `execution {stopped, step, error}` | ADAPTABLE |
| Run a fresh verification | `cli.verify_project` | ADAPTABLE (long job) |
| Evidence screenshots | only if a prior *render* produced `keyframes/*.png` (keyframe flag) — **verification never screenshots** | EXTENSION REQUIRED / conditional |

### 8.3 Semantics that must be preserved [Verified]

- `UNVERIFIED` ≠ `FAIL`. The three-valued logic in `verification.py:760-787` must not be collapsed into "failed" or "passed".
- `NOT_ASSERTED` is a real terminal status meaning the project has no assertions at all — not an error.
- `OBSERVED` means the step ran with no assertion to judge. It is not a pass.
- `warnings` are part of the report and must be shown.
- The report is **deterministic** (canonical ordering via `_sorted_refs`, `_canonical`). Do not re-order or summarise away fields.

### 8.4 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│ VERIFICATION    ● PASS 9/9 · 41 assertions · [Run verification]           │
├───────────────────────────────┬───────────────────────────────────────────┤
│ VERIFICATION MATRIX           │  EVIDENCE VIEWER                          │
│ step │ action │ status │ #    │  Step 07 · PASS · all_assertions_passed    │
│ 01   │ click  │ PASS   │ 2    │  ✓ assertion visible #checkout             │
│ 02   │ type   │ FAIL   │ 1    │  url  before → after                      │
│ 03   │ wait   │ UNVERIFIED      │  changes · contradictions · stability    │
│       (status → matrix cell)  │  event_refs [12,15,18]  (scroll to event) │
└───────────────────────────────┴───────────────────────────────────────────┘
```

---

## 9. Render / Export Workspace Reconnaissance

### 9.1 The pipeline as it exists [Verified]

`cli.render_project` → preflight (`preflight_managed_narration` when `script.yaml` exists) → optional `resolved-project.json` → `PlaywrightCapture().capture` (video recording + events) → `FFmpegRenderer.render` → `validate_output` → evidence dict (CLI writes `report.json`).

`FFmpegRenderer.render` (`render.py:789-985`) stages:
1. `scenes_from` + `hold_scenes`; compute body length, transition-style-dependent tail.
2. Managed narration plan (if script.yaml exists) → `write_plan`; else `plan_render_audio`.
3. `export_subtitles` → `captions.ass` + `walkthrough.srt`.
4. `make_card` → `opening.png` / `closing.png`.
5. `run_ffmpeg` opening card → `opening.mp4`; `closing.mp4`.
6. Build the body filter graph (camera zoompan, captions, annotations, cursor) → `body.mp4`.
7. `segments.txt` → concat → `walkthrough.mp4` (silent).
8. `plan_render_audio` + `mux_audio` → audio mix (managed or legacy); `visual-report.json`.
9. `validate_output` → decode check (`1920x1080`, `30 fps`, AAC), returns `{path, duration_seconds, resolution, fps, decode, bytes, audio?}`.

Artifacts produced in the run directory: `walkthrough.mp4`, `walkthrough.srt`, `captions.ass`, `opening.png/mp4`, `closing.png/mp4`, `body.mp4`, `segments.txt`, `keyframes/step-NN.png` (only for `keyframe: true` steps), `failure.png` on failure, `events.jsonl`, `raw/…` source video, `visual-report.json`, `validation.log`, `ffmpeg.log`; the CLI adds `report.json`.

### 9.2 Progress: what is actually available [Verified — critical]

| Signal | Availability |
|---|---|
| Capture step N of M | **Available by tailing `events.jsonl`** (`step_started`, `step_passed`, `capture_complete`) |
| Render stage boundaries | **Available only as code boundaries** — no callback hook exists in `FFmpegRenderer.render` |
| FFmpeg percentage | **Not available** (`run_ffmpeg` swallows stderr into a return value) |
| `validate_output` result | Available after completion |
| Final evidence | `validate_output` dict + `visual-report.json` |

**Consequence [Blocked].** A percentage bar driven by FFmpeg is **not** available today. The truthful Render workspace can show:
- a **stage list** — Preflight → Capture → Compose → Encode → Validate — driven by coarse markers, and
- **capture step N / M** driven by the events file, and
- **pending / running / done** per stage, not a fabricated 0-100%.
A percentage progress bar requires an additive change to `render.py` (e.g. an optional progress callback on `FFmpegRenderer.render` or a `Popen`-based `run_ffmpeg`). This is a small, backward-compatible extension but must be planned, not assumed.

### 9.3 Output information [Verified]

`validate_output` returns `path`, `duration_seconds`, `resolution [1920,1080]`, `fps 30`, `decode: "passed"`, `bytes`, optional `audio {codec, decode}`. `report.json` `evidence` additionally carries `steps_passed`, `assertions_passed`, and `visual {summary, warnings, notes, report}` (`cli.py:135-139`).

### 9.4 Render history [Verified]

There is **no** render-history store. Each run is a directory the caller chose. Any history list is a NEW FEATURE; it can be introduced cheaply as a `runs/` directory scan, but only after a decision about where runs live (see §18).

### 9.5 Output-location access [Verified]

- "Open folder in Explorer" requires a shell call (`os.startfile`/`subprocess`) from Python — not exposed by the API today.
- "Reveal file" / "copy path" is a frontend clipboard action today (already used in `Workspace.tsx` copy-path).
- Playing the rendered `walkthrough.mp4` needs the artifact endpoint (§11).

### 9.6 Visual hierarchy [Proposed]

```
┌───────────────────────────────────────────────────────────────────────────┐
│ RENDER / EXPORT      ● Ready   [Render now]   run: output/2026-12-31-01    │
├───────────────────────────────────────────────────────────────────────────┤
│ ┌───────────────────────────────┐  STAGES                                │
│ │  VIDEO PREVIEW (walkthrough)  │  02 Capture  ███████ 3/12 steps         │
│ │  ▶ 00:42 · 1920×1080 · 30 fps │  03 Compose  ✓                          │
│ │  [play]  [open folder]        │  04 Encode   ● running                  │
│ └───────────────────────────────┘  05 Validate ○ waiting                 │
├───────────────────────────────────────────────────────────────────────────┤
│ OUTPUT    walkthrough.mp4 · 42.3 s · 12.4 MB · AAC · validation passed     │
│ WARNINGS  visual-report warnings (if any)                                 │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 10. Workspace-Specific Visual Identity Plan

The six workspaces must read as **one product** (same tokens, same chrome) but **six different working surfaces**. Rule: a workspace's "hero" visual is the *object the user is actually changing or inspecting*, never a decoration.

| Workspace | Primary activity | Meaningful representation | Backed by | Distinctive element | Must **not** be built |
|---|---|---|---|---|---|
| Recording Studio | Observe a browser session → review candidates | **Session console**: live event feed + elapsed timer + candidate list | `events.jsonl` growth; `Job` timestamps; `CandidateWorkflow` | Live-feed pulse and timer | Camera preview, audio meters |
| Workflow Editor | Author the ordered steps | **Step pipeline** (linear chain) + step inspector | `Project.workflow` | Vertical action-pipeline with per-step selector/caption/assertion badges | Node-graph dependencies |
| Presentation Editor | Shape how each scene reads | **Storyboard cards** + **scene timeline** | `Action.cues/annotations/zoom/transition/pause`; `Scene` after capture | Storyboard strip + timing bar | Video editor / multi-track NLE |
| Narration Studio | Write, approve, time and hear narration | **Timeline with segments** + script beside audio + playhead | `plan.json` (absolute seconds), `AudioEntry.duration_s`, `script.yaml` | Segment bars + playhead | Fake waveform (until peak data exists) |
| Verification | Understand trustworthiness | **Verification matrix** + evidence viewer | `verification-report.json` | Matrix status cells (PASS/FAIL/UNVERIFIED/…), evidence drawer | Invented guarantees |
| Render / Export | Produce & deliver the video | **Video preview** + stage list + output facts | `walkthrough.mp4` via artifact endpoint; `validate_output` | Big preview player + stage ladder | Fabricated percentage bar |

**Shared identity rules [Proposed].**
- Same `--bg/--panel/--accent` tokens, same `.glass` top bar with breadcrumb, same `.chip`/`.pill` grammar.
- Each workspace may introduce **one** distinctive "canvas" component; everything else reuses the GUI-01 surfaces.
- All status colours use the existing palette: `--accent` success, `--amber` warning, `--danger` failure, `--sky` info, `--violet` neutral/observed, `--dim` unverified.
- Every "not yet available" state reuses `.upcoming-panel` with honest copy (GUI-01 behaviour), not placeholders that look real.

---

## 11. Backend Capability Matrix

Legend: **EXISTING** = callable today, no app-layer work. **ADAPTABLE** = engine function exists, needs only a thin service/route wrapper and read model. **EXT. REQUIRED** = a new backend capability is needed. **NEW FEATURE** = does not exist at all; scope decision needed.

### 11.1 Shared platform capabilities

| Capability | Class | Module / function | Notes |
|---|---|---|---|
| Project read (validated model) | EXISTING | `config.load_project` | already used |
| Persist an edit (path-preserving, atomic, validated) | EXISTING | `persistence.update_project_document` | **not exposed by any route** |
| Structured errors | EXISTING | `app/errors.py` | reuse |
| Project document snapshot | EXISTING | `ProjectSession.document` | already held in `ProjectService` |
| Job state machine | EXISTING | `app/jobs.py` `JobManager` | no workers |
| Worker threads / job execution | **EXT. REQUIRED** | new `app/services/jobs runner` | needed for verification, render, synthesis, recording |
| Job create/cancel routes | **EXT. REQUIRED** | `api.py` | `GET /api/jobs*` exist; `POST` does not |
| Streaming progress (SSE/polling) | **EXT. REQUIRED** | `api.py` + frontend | polling is the smallest option |
| **Artifact endpoint** (image/audio/video, project-scoped) | **EXT. REQUIRED** | new route + containment checks | CSP already allows `'self'`; do not expose arbitrary paths |
| File-picker for arbitrary file (import audio) | **EXT. REQUIRED** | `dialogs.py` + route | existing dialog only picks folders/projects |
| "Open in Explorer" | **EXT. REQUIRED** | new route calling `os.startfile` | direct user action only, no path input |
| Doctor/diagnostics read model | ADAPTABLE | `doctor.run_checks`, `tts_diagnostics` | for Render preflight + Narration TTS checks |

### 11.2 Workflow Editor capabilities

| Capability | Class | Entry point |
|---|---|---|
| Read full `Project` document | ADAPTABLE | `ProjectService._detail` → extended read model |
| Save a patch to the project | ADAPTABLE | `persistence.update_project_document` + route |
| Per-field validation feedback | ADAPTABLE | Pydantic `ValidationError` → `AppError(code="invalid_project")` |
| Step reorder | EXISTING (in-memory) | reorder `workflow` list via patch |
| Add/remove step | EXISTING (patch) | `workflow` list length ≥ 1 enforced by `Project` |

### 11.3 Presentation Editor capabilities

| Capability | Class | Entry point |
|---|---|---|
| Storyboard from project data | ADAPTABLE | `Action.cues/annotations/pause/zoom/transition` |
| Scene timing after capture | ADAPTABLE | `render.scenes_from`, `hold_scenes` (needs a timing capture) |
| Caption/annotation diagnostics | ADAPTABLE | `render.diagnose` (needs a capture) |
| Thumbnails | **EXT. REQUIRED** | frame grab from `walkthrough.mp4` or a keyframe capture pass |
| Video preview | ADAPTABLE once the artifact endpoint exists | `walkthrough.mp4` |

### 11.4 Narration Studio capabilities

| Capability | Class | Entry point |
|---|---|---|
| Script read/write | EXISTING | `narration_script.load_script/write_script` |
| Script review payload | EXISTING | `review_script` |
| Draft from evidence | EXISTING | `draft_project_script` |
| Import user script | EXISTING | `import_user_script` |
| Approval construct + check | EXISTING | `create_tts_config`, `approve_script`, `check_approval`, `approval_blockers` |
| SAPI voice enumeration | EXISTING (optional extra) | `tts.list_sapi_voices` |
| Sherpa voice enumeration | **EXT. REQUIRED** | none exists; numeric `speaker_id` only |
| Synthesize | ADAPTABLE (long job) | `narration.synthesize_project` |
| Import uploaded audio | ADAPTABLE (+ file picker route) | `narration.import_audio` |
| Timing plan | ADAPTABLE (needs a capture) | `narration_alignment.build_managed_plan` / `preview_narration` |
| Audio playback | **EXT. REQUIRED** | artifact endpoint |
| Waveform | **EXT. REQUIRED** | no data; FFmpeg peak envelope would be new |
| Segment-level regenerate | **EXT. REQUIRED** | current synthesis is manifest-wide |

### 11.5 Verification capabilities

| Capability | Class | Entry point |
|---|---|---|
| Run verification | ADAPTABLE (long job) | `cli.verify_project` / `PlaywrightCapture(verification=True)` + `build_verification_report` |
| Read report | ADAPTABLE | read `verification-report.json` via artifact/report read model |
| Evidence detail | EXISTING | report `steps[].evidence` |
| Screenshots | **Blocked** | verification never screenshots; only render keyframes exist |

### 11.6 Render / Export capabilities

| Capability | Class | Entry point |
|---|---|---|
| Run render | ADAPTABLE (long job) | `cli.render_project` |
| Fresh run directory | ADAPTABLE | create unique dir in `Application` |
| Capture step progress | ADAPTABLE | tail `events.jsonl` |
| Stage markers | **EXT. REQUIRED** | need a small hook in `FFmpegRenderer.render` (or derived by file presence) |
| FFmpeg percentage / cancellation | **EXT. REQUIRED** | `run_ffmpeg` uses `subprocess.run` |
| Output facts | EXISTING | `validate_output`, `report.json` |
| Video preview | **EXT. REQUIRED** | artifact endpoint |
| Open output folder | **EXT. REQUIRED** | new route |
| Render history | NEW FEATURE | no store exists |

### 11.7 Recording capabilities

| Capability | Class | Entry point |
|---|---|---|
| Start/stop a passive session | ADAPTABLE (long job) | `recording.RecordingSession` on a worker thread |
| Live event feed | **EXT. REQUIRED** | no endpoint; `read_events` exists to read a file |
| Candidate aggregation | EXISTING | `candidates.aggregate_log` |
| Candidate editing | EXISTING (in-memory) | `CandidateWorkflow` methods |
| Candidate review persistence | **EXT. REQUIRED** | none exists |
| Generate project from candidates | ADAPTABLE | `candidate_workflow_to_project` + `save_project` (or `update_project_document`) |
| Session history | NEW FEATURE | none |

---

## 12. Cross-Workspace Dependencies

### 12.1 Artifact flow [Verified]

```
(Recording)  events.jsonl ──aggregate_log──▶ CandidateWorkflow ──▶ Project YAML
                                                                       │
(Workflow Editor) ── writes ──▶ <project>/workflow.yaml  ◀── Presentation Editor (same file)
                                       │
              ┌────────────────────────┼───────────────────────────┬──────────────────┐
              ▼                        ▼                           ▼                  ▼
   Verification (events→report)   Render (events→scenes→mp4)   Narration (script/audio)
              │                        │                           │
              │                        ├─ plan.json ───────────────┤ (timing truth)
              │                        │  visual-report.json        │
              ▼                        ▼                           ▼
   verification-report.json     walkthrough.mp4 ──▶ video preview  waveform (future)
```

### 12.2 Hard dependencies (must be built in this order) [Verified]

| Dependency | Why | Consequence |
|---|---|---|
| **Workflow file** → everything | every workspace reads `Project` | Workflow Editor/read model first |
| **Workflow/script edits invalidate approval** | `check_approval` hashes workflow identity | Narration Studio must read the workflow state and show staleness |
| **Timing plan requires a capture** | `plan.json` written only by render/preview | Narration and Presentation timelines need a capture job first |
| **Keyframes require a render capture + `keyframe: true`** | `browser._capture_render:914` | thumbnails are a post-render artifact |
| **Verification/render require an empty dir** | `cli.py:111-112`, `:165-166` | a run-directory allocator is shared infrastructure |
| **Narration audio must exist before render** | `preflight_managed_narration` | Narration Studio logically precedes a *managed* render |
| **Artifact endpoint** → all visual media | CSP + JSON-only API | media cannot be shown before it exists |

### 12.3 Dependency-ordered implementation recommendation [Proposed]

```
GUI-02 Workflow Editor  ──▶ GUI-03 Presentation Editor ──▶ GUI-04 Verification
        │                              │                        │
        │                              │                        ├─ introduces job runner
        │                              │                        └─ introduces artifact endpoint
        │                              │                               │
        │                              └──────────────▶ GUI-05 Render / Export
        │                                                      │
        │                                                      ▼
        └──────────────────────────────────────────▶ GUI-06 Narration Studio
                                                               │
                                                               ▼
                                                        GUI-07 Recording Studio
```

---

## 13. Shared Component Strategy

**Principle:** implement each shared capability once, in the earliest slice that needs it, and reuse it in the rest.

### 13.1 Backend shared increments [Proposed]

| ID | Increment | Introduced in | Reused by |
|---|---|---|---|
| **B1** | `ProjectService` extended read model + `PUT/PATCH /api/project` via `update_project_document` | GUI-02 | GUI-03, GUI-06 |
| **B2** | Artifact endpoint (`GET /api/project/artifact?kind=…`) with containment + allow-list (report JSON, keyframes image, audio file, `walkthrough.mp4`) | GUI-04 | GUI-05, GUI-06, GUI-07 |
| **B3** | Job runner (`POST /api/jobs`, `POST /api/jobs/{id}/cancel`, worker thread, polling-friendly `GET /api/jobs/{id}` already exists) | GUI-04 | GUI-05, GUI-06, GUI-07 |
| **B4** | Run-directory allocator (fresh, empty, per attempt) | GUI-04 | GUI-05 |
| **B5** | Read model for `verification-report.json`, `plan.json`, `visual-report.json` | GUI-04 / GUI-06 | GUI-05 |
| **B6** | File-picker route for audio import | GUI-06 | — |
| **B7** | Open-in-Explorer route (`os.startfile`) — explicit user action only | GUI-05 | — |

**One-writer rule [Proposed].** All project edits go through `persistence.update_project_document`. No workspace writes YAML directly. All long work goes through `JobManager` + a worker thread. All media goes through the artifact endpoint. Nothing else may open files.

### 13.2 Frontend shared components [Proposed]

| Component | Purpose | Used by |
|---|---|---|
| `useResource<T>` hook | GET + loading/error/retry, in-flight cancellation | all six |
| `useJob(id)` hook | poll `GET /api/jobs/{id}` until terminal | GUI-04/05/06/07 |
| `WorkspaceHeader` | the existing top bar + a right-hand action slot | all six |
| `Timeline` / `Track` | a shared absolute-time axis with segment bars and a playhead | GUI-03, GUI-06 |
| `MediaPlayer` | `<video>`/`<audio>` bound to an artifact URL with playback controls | GUI-05, GUI-06 |
| `StatusBadge` | status → colour token mapping from the closed vocabularies | all six |
| `ConfirmBar` / `DirtyBar` | unsaved-change/save affordance | GUI-02, GUI-03, GUI-06 |
| `EmptyState` | the existing `.upcoming-panel` pattern for "nothing yet" | all six |

**Design system rule [Proposed].** No new global tokens, no second palette, no CSS framework. New workspace CSS extends `styles.css` using existing variables and the existing naming pattern (e.g. `.pipeline-*`, `.matrix-*`, `.timeline-*`).

---

## 14. Recommended Implementation Sequence

### 14.1 Why this order [Proposed]

| Order | Slice | Product value | Backend readiness | Complexity | Why here |
|---:|---|---|---|---|---|
| 1 | **Workflow Editor** | ★★★★ | ★★★★★ (`update_project_document` exists) | Medium | Owns the data contract everyone reads; introduces B1; no browser/media |
| 2 | **Presentation Editor** | ★★★ | ★★★★ (read-only view of same model) | Medium | Reuses B1; no new backend until media; validates the `Action` ↔ presentation mapping |
| 3 | **Verification** | ★★★ | ★★★★ (report builder exists) | Medium-High | Cheapest first **job runner** adoption; introduces B2/B3/B4/B5 |
| 4 | **Render / Export** | ★★★★★ | ★★★ | High | Reuses B3/B4; the actual deliverable; needs stage markers + preview |
| 5 | **Narration Studio** | ★★★★ | ★★★ (engine strong, timing needs capture) | High | Needs B3/B2 + timing plan; introduces script editor/approval UX |
| 6 | **Recording Studio** | ★★★ | ★★ (Playwright threads, no persistence) | Highest | Needs B3; introduces interactive worker session and candidate review |

### 14.2 Rationale for the first slice

**GUI-02 = Workflow Editor.** It should come first because:
1. **Data hub.** Every later workspace renders or edits `Project`/`Action`. Building the full read model plus the one safe write path first prevents six inconsistent ad-hoc serializers.
2. **Backend ready.** `persistence.update_project_document` already implements the hard part (path-preserving, atomic, validated). The remaining work is a read model and one route — low engine risk.
3. **Immediate product value.** GUI-01's starter project is a single `wait` step that the user cannot change. The Workflow Editor turns the existing project into an editable walkthrough immediately.
4. **Lowest risk.** No browser, no FFmpeg, no worker thread, no media, no schema change.
5. **Sets the pattern.** It establishes the "extend read model + expose write" pattern every editor reuses.

### 14.3 Scope guard [Proposed]

Each slice below is bounded to one workspace plus the named shared increments. Do **not** implement a later slice's workspace inside an earlier slice.

---

## 15. Individual Slice Specifications

> Each slice is independently implementable, reviewable and verifiable. "Dependencies" lists prior slices and shared increments.

### Slice GUI-02 — Workflow Editor

1. **Objective.** Make the active project's workflow readable and editable from the GUI, with safe atomic save.
2. **Scope.** A new `workflow` workspace section (replace `Upcoming`). Read the full `Project` document; edit `Action` fields, step order, deletion, addition; save via a single validated patch.
3. **Primary user journey.** Open project → Workflow Editor → select a step → edit action/selector/caption/assertions → add/reorder/remove steps → Save → reload confirms.
4. **UI components.** Step pipeline list; step inspector panel (tabs: Action, Caption, Assertions, Camera); project panel (branding, opening/closing cards, visuals); `DirtyBar` + Save; validation banner; `StatusBadge` for per-step validity.
5. **Distinctive visual features.** Linear **step pipeline** with action-tone badges, index and readiness; inspector docked beside it. No fake graph.
6. **Backend integration.** Adds **B1**: extended `ProjectDetail` (full `Action` fields, assertions, cues, annotations, visuals, audio, capture, branding) and `PATCH /api/project` → `persistence.update_project_document` → revalidate → re-detail.
7. **New functionality required.** Extended read model; one route; no new engine logic.
8. **Dependencies.** None (uses existing session/document).
9. **Functional acceptance criteria.** Loading a project shows every field (no silent omission); editing a caption and saving persists to YAML retaining relative paths; an invalid edit (e.g. `click` without selector) is rejected with a field-level message and the file is unchanged; reorder and delete persist; `Project` min-length validation is respected (cannot delete the last step).
10. **Visual acceptance criteria.** Reads as the same product as GUI-01 (tokens, top bar); pipeline is the hero; no placeholder/`Upcoming` copy remains for this section; responsive at 960×760 (audit's narrow-window constraint).
11. **Testing requirements.** Backend: pytest for the new route (valid patch, invalid patch, path preservation, no partial write, re-detail). Frontend: `tsc --noEmit && vite build`; manual narrowing check. Regression: existing `tests/test_app_*.py` still pass.

### Slice GUI-03 — Presentation Editor

1. **Objective.** Let the user shape each scene's presentation: caption, cues, annotations, camera move, transition, pause.
2. **Scope.** `preview` section. Read presentation fields; edit them via the same B1 save path; show a **storyboard** driven by project data and a **scene timeline** that uses real `Scene` timings only when a capture/timing plan exists.
3. **Primary user journey.** Open project → Presentation Editor → see storyboard of scenes → select a scene → edit caption/cues/annotation/zoom/transition → Save → optionally "Preview timing" to see real durations.
4. **UI components.** Storyboard strip (scene cards); scene timeline bar (opening/body/closing with scene segments); scene inspector; "Preview timing" action; diagnostics panel (from `diagnose` when available).
5. **Distinctive visual features.** Storyboard cards showing caption text + nominal duration + transition; timeline with playhead when timings exist.
6. **Backend integration.** Reuses B1; adds a `presentation` read model composed from `Project` fields. Timing (optional) via a `timing` job reusing the job runner (B3) — reuses `PlaywrightCapture(timing_only=True)` / `build_managed_plan` for timing only.
7. **New functionality required.** A timing-capture job route (if timing preview is in scope); no new engine logic. **Thumbnails are explicitly out of scope** (EXT. REQUIRED).
8. **Dependencies.** GUI-02 (B1; job runner if timing preview is included).
9. **Functional acceptance criteria.** Storyboard reflects all scenes; editing a caption/cue/annotation persists; a scene without a capture shows nominal duration clearly labelled as nominal; with a timing plan, scene durations match `Scene.start/end`.
10. **Visual acceptance criteria.** Storyboard is the hero and visually distinct from the pipeline; no images claimed where none exist; consistent top bar/tokens.
11. **Testing requirements.** Backend: patch of cue/annotation arrays round-trips; invalid cue (end ≤ start) rejected. Frontend build; responsive check.

### Slice GUI-04 — Verification Workspace

1. **Objective.** Run verification and make evidence/trustworthiness understandable.
2. **Scope.** `verification` section. Run verification as a job; render the **verification matrix** and **evidence viewer** from `verification-report.json`.
3. **Primary user journey.** Open project → Verification → "Run verification" → watch stage status → read matrix → select a step → inspect evidence, assertions, contradictions, warnings → follow event references.
4. **UI components.** Status summary (overall + counts); verification matrix; evidence viewer (assertions, url before/after, unverified changes, contradictions, stability, warnings, event refs); run button + job status.
5. **Distinctive visual features.** Matrix of status cells (five closed statuses) with colour-coded grammar; evidence drawer.
6. **Backend integration.** Introduces **B3 job runner** (`POST /api/jobs` verify kind), **B2 artifact endpoint** (report JSON, keyframes if present), **B4 run-directory allocator**, **B5 report read model**. Engine: `PlaywrightCapture(verification=True)` → `build_verification_report`.
7. **New functionality required.** Job execution on a worker thread; report read model; artifact endpoint; cancellation (between stages at minimum).
8. **Dependencies.** GUI-02 (project state); introduces the shared increments for GUI-05/06/07.
9. **Functional acceptance criteria.** Running verification produces a report matching the CLI; overall status and counts come from the report (never recomputed); `UNVERIFIED` and `NOT_ASSERTED` and `OBSERVED` are shown distinctly from `PASS`/`FAIL`; a failed/stopped execution surfaces `execution.stopped`; cancellation stops the job and reports `cancelled`; a second run gets a fresh directory.
10. **Visual acceptance criteria.** Matrix is the hero; evidence viewer makes pass/fail/unverified/unobserved immediately distinguishable; no invented guarantees; empty state explains "no assertions".
11. **Testing requirements.** Backend: job create/run/cancel lifecycle; report read model shape; artifact containment (only project-scoped). Frontend: build; matrix rendering for each status. Regression: verification tests + app tests.

### Slice GUI-05 — Render / Export Workspace

1. **Objective.** Produce the finished walkthrough, follow real progress and deliver the file.
2. **Scope.** `export` section. Preflight (doctor + narration approval state), render as a job, **stage list**, capture step N/M, output facts, video preview via artifact endpoint, open-folder action.
3. **Primary user journey.** Open project → Export → read preflight → "Render" → watch stages/steps → on success see `walkthrough.mp4` play, output facts, and open the folder.
4. **UI components.** Preflight checklist; stage ladder; capture progress (`N/M` from events); output facts card; video preview player; error presentation (`failure.png` / logs / message); open-folder.
5. **Distinctive visual features.** Prominent **video preview**; **stage ladder** (Preflight → Capture → Compose → Encode → Validate) — statuses only.
6. **Backend integration.** Reuses B3/B4/B2. Adds a render job that calls `cli.render_project` into a fresh run directory. For stage markers, add a minimal additive progress callback to `FFmpegRenderer.render` (or derive stages from file presence). `doctor.run_checks` for preflight. Open-in-Explorer route (B7).
7. **New functionality required.** Render job; stage instrumentation (additive, small); output read model; open-folder route.
8. **Dependencies.** GUI-04 (job runner, artifact endpoint, run dir).
9. **Functional acceptance criteria.** Render runs and `walkthrough.mp4` validates (`1920x1080`, 30 fps, decode passed); progress shows the real stage and real capture step, never a fabricated percentage; a failed render surfaces the error and the failure artifact; a non-empty dir is never reused; output facts match `validate_output`.
10. **Visual acceptance criteria.** Preview is central; stage ladder is honest; completion state is clear; error state is actionable.
11. **Testing requirements.** Backend: render job lifecycle; stage marker callbacks (unit); run-dir uniqueness; `validate_output` passthrough. Frontend build; preview loads via artifact URL (CSP check).

### Slice GUI-06 — Narration Studio

1. **Objective.** Draft, review, approve, synthesize and hear narration with a real timeline.
2. **Scope.** `narration` section. Script editor; approval panel; synthesis; uploaded audio; timing plan; preview playback.
3. **Primary user journey.** Open project → Narration Studio → draft or import script → fix `needs_review` segments → choose engine/voice and approve → synthesize → preview timing (`plan.json`) → play `preview.m4a` → read segment statuses.
4. **UI components.** Script editor per segment (status, reasons, provenance); approval panel (engine, voice, TTS config, validity); synthesis/save actions; **timeline** (from `plan.json`) with segment bars and playhead; playback controls; import audio file picker.
5. **Distinctive visual features.** Timeline with absolute-second segments, scene windows, slack/overflow, and a playhead synchronized to the preview audio. Optional waveform **only** if the peak-envelope extension is approved.
6. **Backend integration.** Reuses B3/B2. Adds routes for script read/write, review payload, approval, synthesize, import-audio (B6 picker), and a timing/preview job. Reads `plan.json` via B5. Uses `tts.list_sapi_voices`; sherpa speaker ID is manual (or deferred).
7. **New functionality required.** Script/approval/synthesis service methods; file picker route; plan read model; (optional) FFmpeg waveform extractor; per-segment regeneration (optional).
8. **Dependencies.** GUI-04 (job runner, artifact endpoint, B5). Logically after render/timing exists.
9. **Functional acceptance criteria.** Editing script text invalidates approval (badge shows stale) and blocks synthesis until re-approved; `check_approval` result is shown verbatim; synthesis respects cache/generated/uploaded statuses; `plan.json` timeline matches `build_managed_plan`; statuses use the closed vocabulary (`fits`, `overflow_blocked`, …); no waveform is shown unless real peak data exists.
10. **Visual acceptance criteria.** Timeline is the hero; script and audio sit side-by-side; playhead moves with playback; no fake waveform.
11. **Testing requirements.** Backend: script route round-trip; approval invalidation; synthesize job; plan read model; artifact endpoint for audio. Frontend build; timeline renders for each status.

### Slice GUI-07 — Recording Studio

1. **Objective.** Record a browser session, review the candidate workflow and generate a project.
2. **Scope.** `recording` section. Launch config; start/stop session as a job; live event feed; candidate review/edit; generate project.
3. **Primary user journey.** Recording Studio → set URL/browser → Start recording → interact in the browser → Stop → review candidate steps → resolve/edit → provide metadata → Generate project → open in Workflow Editor.
4. **UI components.** Launch config; session console (state, elapsed timer, live feed); stop control; candidate list (action/selector/value readiness); candidate editor; metadata form; "Generate project".
5. **Distinctive visual features.** **Live session console** with pulsing recording indicator, elapsed timer, and an auto-scrolling event feed. **No camera/audio meter** (Blocked).
6. **Backend integration.** Reuses B3. Adds a recording job that owns `RecordingSession` on a worker thread; a live-feed route reading the session `events.jsonl`; candidate aggregation/edit routes; a generate route using `candidate_workflow_to_project` + `save_project` (fresh project) or `update_project_document`.
7. **New functionality required.** Recording worker with same-thread start/stop; live event feed endpoint; candidate review persistence; project generation route; file/metadata collection.
8. **Dependencies.** GUI-04 (job runner). Independent of narration/render otherwise.
9. **Functional acceptance criteria.** Start launches a visible browser; Stop closes it and finalises `events.jsonl`; the live feed shows only real emitted events; candidate list match `aggregate_log`; the review edit is reflected in generation; generation requires explicit metadata (never fabricated) and rejects non-executable candidates.
10. **Visual acceptance criteria.** Console is the hero; timer/pulse are honest; no simulated controls.
11. **Testing requirements.** Backend: job lifecycle for a fake `RecordingSession` (unit, no real browser); live feed reads real events; candidate route round-trip; generate route. Frontend build. (Real-browser manual test is the acceptance gate.)

---

## 16. Technical Risks and Constraints

| Risk | Evidence | Severity | Mitigation |
|---|---|---|---|
| **No artifact/media endpoint** blocks all media | `api.py` JSON-only; CSP | High | B2, project-scoped allow-list; never arbitrary paths |
| **`ProjectDetail` too thin** | `projects.py:251-291` | High | Extend read model once (B1) |
| **No job runner** | `app/jobs.py` no workers | High | B3 worker thread; polling |
| **Playwright sync/thread affinity** | `recording.py:193`, `browser.py:889` | High | Dedicated worker thread; never on HTTP handler |
| **FFmpeg progress & cancellation impossible** | `render.run_ffmpeg` `subprocess.run` | Medium-High | Honest stage list only; additive callback if approved |
| **Waveform is non-existent** | no code/grep | Medium | Defer; optional FFmpeg peak envelope; never fake |
| **Timing plan needs a capture** | `narration_alignment.py:784` | Medium | Label "no timing yet"; make preview a job |
| **Editing invalidates approval** | `check_approval` hash | Medium | Surface staleness; never auto-approve |
| **Path-baking on naive save** | `load_project` absolutises | Medium | Use `update_project_document` only |
| **Empty-directory rule** | `cli.py:111-112,165-166` | Medium | B4 run-directory allocator |
| **Keyframes only from render capture** | `browser._capture_render:914` | Medium | No thumbnail promises pre-render |
| **WebView2 codec support** | pywebview edgechromium | Medium | Validate mp4(H.264/AAC) playback early in GUI-05 |
| **CSP `blob:` allowance** | `api.py:322` | Low | Same-origin artifact URL is permitted |
| **Long file lists / large report JSON** | report can be large | Low | Summary-first, lazy detail |
| **Recording review is in-memory only** | `CandidateWorkflow` | Medium | Persist candidate JSON sidecar (decision §18) |
| **No render history** | none | Low | Out of initial slices; decision §18 |
| **Concurrent edits / two windows** | no locks | Low-Medium | Single active project per app; atomic write |
| **Scope creep into video editor / NLE** | — | High (process) | Presentation Editor is storyboard+timeline only; no cutting/splitting |

**Explicitly out of scope for GUI-02..07 unless separately approved:** camera/audio recording, waveform unless the extension is approved, render percentages, node-based workflow graphs, a multi-track NLE, render history, plugin/provider import UIs.

---

## 17. Testing and Acceptance Strategy

### 17.1 Per-slice gates [Proposed — matches GUI-01 practice]

1. **Backend tests** (pytest) for every new route: happy path, validation error, security (token/containment), no partial write. Existing `tests/test_app_api.py`, `test_app_projects.py`, `test_app_persistence.py`, `test_app_jobs.py` must remain green.
2. **Frontend build**: `cd frontend && npm run build` (`tsc --noEmit && vite build`) must be clean.
3. **Regression**: the relevant engine tests (`test_verification*.py`, `test_narration*.py`, `test_candidates.py`, `test_orchestration.py`) unchanged.
4. **Live manual acceptance** on the desktop shell; narrow-window check (960×760) as in the AN-06 audit.
5. **Anti-fabrication check**: every displayed number/visual is traced to a real field or artifact. No simulated progress, no placeholder data.

### 17.2 Shared assertions to test once [Proposed]

- Read model completeness (all `Action`/`Project` fields round-trip through the API).
- `update_project_document` preserves relative paths after an edit.
- Job lifecycle: create → running → terminal; cancellation sets `cancelled`.
- Artifact endpoint containment: rejects traversal, rejects paths outside the active project, requires the token.
- CSP still allows same-origin media.

### 17.3 Acceptance document

Each slice should produce a short acceptance note under `docs/milestones/` (as `AN-06_GUI-01_PASS1_ACCEPTANCE_AUDIT.md` did) recording evidence, findings and the final decision.

---

## 18. Outstanding Decisions

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | Artifact endpoint shape | (a) `GET /api/project/artifact?path=` relative project paths with allow-list; (b) fixed typed routes (`/artifact/report`, `/artifact/audio/{step}`, `/artifact/video`) | **(b) typed routes** — smallest attack surface, easiest containment |
| D2 | Progress channel | (a) polling `GET /api/jobs/{id}`; (b) SSE; (c) WebSocket | **(a) polling** — no new transport, reuses `Job` |
| D3 | Stage progress for render | (a) stage list only; (b) additive progress callback in `render.py`; (c) FFmpeg `Popen` percentage | **(a) now, (b) if approved** |
| D4 | Waveform | (a) defer; (b) FFmpeg peak-envelope extension | **(a) defer**, revisit after Narration MVP |
| D5 | Thumbnails | (a) none pre-render; (b) frame-grab from rendered mp4; (c) extra keyframe capture | **(a)**, then **(b)** once a video exists |
| D6 | Candidate review persistence | (a) JSON sidecar `review.json`; (b) convert to project only; (c) no persistence | **(a)** sidecar, so a reload survives |
| D7 | Render history location | (a) `output/` scan; (b) `Application` run registry; (c) none | **(a) later**, not in GUI-05 |
| D8 | Narration per-segment regeneration | (a) whole-manifest only; (b) single-segment API | **(a) first**, **(b)** optional |
| D9 | Sherpa voice picker | (a) numeric speaker id input; (b) enumeration extension | **(a)** first |
| D10 | Section labelling | align labels to the brief ("Presentation Editor", "Render / Export") vs. existing `workspaceSections` labels | **Keep existing labels**; adjust copy only if the product owner asks |

---

## 19. Final Recommendations

### 19.1 Proposed roadmap [Proposed]

```
GUI-02  Workflow Editor      → B1 (project read model + save)
GUI-03  Presentation Editor  → reuses B1 (+ optional timing job)
GUI-04  Verification         → B2 artifact, B3 job runner, B4 run dir, B5 report read model
GUI-05  Render / Export      → reuses B2/B3/B4 (B7 open folder, optional stage callback)
GUI-06  Narration Studio     → reuses B2/B3 (B6 file picker; optional waveform)
GUI-07  Recording Studio     → reuses B3 (live feed, candidate review, generate)
```

### 19.2 First implementation slice

**GUI-02 — Workflow Editor**, with shared increment **B1** (extended `ProjectDetail` read model + `PATCH /api/project` via `persistence.update_project_document`).

**Why first:** it is the data contract for the whole application, its persistence primitive already exists and is safe, it requires no browser, media or worker, it converts the GUI-01 starter project into a real editable walkthrough immediately, and it establishes the "extend read model, single write path" pattern every later workspace reuses.

### 19.3 Closing principle

Vouchreel should read as **one cohesive production environment**: the same navy/emerald/cyan identity and chrome across six purpose-built surfaces, each with its own honest hero — pipeline, storyboard, timeline, matrix, preview, session console — and **nothing simulated**. Every workspace shows only what the engine has actually produced; when a capability does not exist, it is labelled as such and deferred rather than drawn.

**Plan the complete experience. Implement it one verified slice at a time.**

---

*End of GUI-02 reconnaissance.*
