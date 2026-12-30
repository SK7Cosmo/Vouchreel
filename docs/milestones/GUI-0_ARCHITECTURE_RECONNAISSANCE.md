# Vouchreel GUI-0 — Architecture Reconnaissance for a GUI-First Experience

**Status:** Read-only reconnaissance; no source, tests, dependencies or configuration were modified  
**Milestone:** GUI-0 (architecture and product-capability investigation)  
**Date:** 2026-12-30  
**Repository state:** branch `feature/m2.10-release-readiness` at `d143760`, with the in-progress M2.10 / AN-3 / AN-5 working-tree changes present (uncommitted)  
**Scope:** Determine the existing architecture, existing graphical capability, GUI architecture options, product information architecture, gaps, risks and an incremental roadmap for a GUI-first Vouchreel.

**Verification legend**

- **[Verified]** — read directly from the repository on 2026-12-30.
- **[Proposed]** — recommendation from this reconnaissance; not implemented.
- **[Assumption]** — expected behaviour that needs confirmation during implementation.

---

## 1. Executive summary

**Verified.** Vouchreel is a pure-Python, Windows-only (Python 3.12) CLI application. The package is a single flat module directory (`vouchreel/`, 26 source modules; `pyproject.toml` `[tool.setuptools] packages`). There is **no user-facing GUI of any kind** today: no desktop toolkit, no web frontend, no local HTTP API, no preview server and no UI dependencies in `pyproject.toml`. Playwright is used only to automate/record a target web application; the generated `walkthrough.mp4` and the bundled `examples/sample/index.html` are artefacts, not a Vouchreel UI.

**Verified.** The business logic is mostly reusable and not terminal-bound. Two public orchestration entry points exist (`vouchreel.cli.render_project`, `vouchreel.cli.verify_project`), alongside direct Python APIs for config (`config.py`), recording (`recording.RecordingSession`), candidate workflow editing (`candidates.CandidateWorkflow`), narration scripting/approval (`narration_script.py`), narration synthesis/import (`narration.py`), alignment/preview (`narration_alignment.py`), verification (`verification.py`), rendering (`render.FFmpegRenderer`) and diagnostics (`doctor.run_checks`). Terminal coupling is concentrated in `cli.py` (Typer command bodies, `typer.echo`/`prompt`, `KeyboardInterrupt` loops, `fail()`).

**Verified main gaps for a GUI**

1. No application service layer or job/progress/cancellation model. Long-running capture, synthesis and rendering are synchronous and blocking (`PlaywrightCapture.capture`, `synthesize_project`, `subprocess.run` in `render.run_ffmpeg`).
2. No way to edit and persist a `Project` back to its YAML file: `config.save_project` refuses to overwrite (`FileExistsError`) and `load_project` normalises relative paths to absolute, so a naive `load → edit → dump` round-trip would bake absolute paths.
3. Candidate workflow review/editing exists only in memory (`CandidateWorkflow` methods); there is no persistence of a reviewed workflow or a review UI payload, and `inspect` is read-only terminal output.
4. No preview surface. `narration preview` produces an audio-only mix and timing plan; there is no visual preview API short of full rendering.
5. No audio playback and no audio-device integration; voice enumeration exists for SAPI5 only (`tts.list_sapi_voices`), not for Kokoro/sherpa speaker IDs.
6. No task registry, project catalogue/recent-projects, file locking or structured error boundary for a UI.

**Recommendation [Proposed].** Introduce a thin Python application service layer (new modules; existing engine/CLI preserved) and build the GUI as a **Python backend with a React/TypeScript frontend over a loopback-only local HTTP API, shown in an embedded WebView2 window (pywebview) with the system browser used during development**. This is evaluated against Python-native desktop, Tauri and Electron in §5. The first usable slice should be project shell + open/create project + workflow inspection/editing + render/export with progress; recording and narration studios follow. The decision on technology and packaging requires product-owner approval (§12).

---

## 2. Verified existing architecture

### 2.1 Directory and package structure [Verified]

- Root: `pyproject.toml`, `README.md`, `docs/`, `examples/`, `tests/`, `vouchreel/`.
- `vouchreel/` is one flat package (no subpackages). Source modules:
  `annotations.py`, `audio.py`, `audio_probe.py`, `browser.py`, `camera.py`, `candidates.py`, `cli.py`, `config.py`, `doctor.py`, `effects.py`, `events.py`, `example.py`, `interfaces.py`, `narration.py`, `narration_alignment.py`, `narration_script.py`, `outcomes.py`, `providers.py`, `recording.py`, `render.py`, `tts.py`, `tts_sherpa.py`, `verification.py`, `__init__.py`, `__main__.py`.
- Entry points (`pyproject.toml:30-33`): `vouchreel = "vouchreel.cli:app"` and deprecated alias `demoforge = "vouchreel.cli:app"`; `__main__.py` runs the same Typer app.
- Dependencies (`pyproject.toml:22`): `playwright`, `pydantic`, `PyYAML`, `typer`, `Pillow`. Extras: `ffmpeg` (`imageio-ffmpeg`), `tts-sapi` (`pyttsx3`), `tts-sherpa` (`sherpa-onnx`), `test` (`pytest`). **No GUI/web-server/JS dependency is declared.**
- Documentation: `docs/architecture.md`, `docs/roadmap/IMPLEMENTATION_PLAN.md`, `docs/milestones/*` (including AN-5), `docs/guides/KOKORO_SETUP.md`. `docs/roadmap/IMPLEMENTATION_PLAN.md` lists M2.11 as "MCP Integration" (planned), unrelated to GUI.

### 2.2 Main entry points [Verified]

- CLI root: `vouchreel/cli.py:54` (`typer.Typer`), `:55-62` narration sub-app, `:71-83` version callback.
- CLI commands: `init` (`:255`), `example` (`:281`), `validate` (`:301`), `explore` (`:311`), `render` (`:323`), `verify` (`:373`), `doctor` (`:410`), `record` (`:442`), `inspect` (`:474`), `generate` (`:514`), `narrate` (`:578`), and `narration` subcommands `draft` (`:623`), `review` (`:681`), `approve` (`:876`), `import-audio` (`:992`), `synthesize` (`:1041`), `preview` (`:1084`).
- Reusable Python orchestration declared in `docs/architecture.md:122-164`:
  - `vouchreel.cli.render_project(project, output, capture_provider=None, renderer=None, *, write_resolved_project=False)` (`cli.py:86`) — capture → render → validate pipeline.
  - `vouchreel.cli.verify_project(project, output, capture_provider=None, *, source=None)` (`cli.py:143`) — render-free verification.
  - Both are importable Python functions, but they live in the CLI module (importing `vouchreel.cli` imports `typer` and all command dependencies).

### 2.3 Core engine and orchestration boundaries [Verified]

- **Interfaces are protocols, not services:** `vouchreel/interfaces.py` defines `CaptureProvider` (`:25`), `VerificationCapture` (`:40`), `Renderer` (`:57`), `NarrationProvider` (`:76`) and `BrowserEffects` (`:93`). Provider selection is explicit only (`vouchreel/providers.py:118-174`); there is no plugin discovery, registry or YAML provider field.
- **Orchestration is command-shaped:** `cli.render_project` and `cli.verify_project` are the two top-level pipelines. Everything else is called by commands directly. There is no `Application`/`Service` class, no dependency–injection container, no job model.
- **Event log is the shared evidence format:** `vouchreel/events.py` (`EventLog` `:20`, `Event` `:12`, `read_events` `:45`). JSONL envelope `{kind, time, step, data}`, schema 2 (`events.py:9`).
- **Model/validation boundary:** Pydantic `StrictModel` (`extra="forbid"`) anchors in `config.py` (`Branding`, `Card`, `Assertion`, `CaptionCue`, `Annotation`, `Action`, `Visuals`, `CaptureOptions`, `AudioOptions`, `Project` at `:149`). Strict validation is reusable by any GUI service layer.

### 2.4 CLI architecture and command dependencies [Verified]

- `cli.py` holds: command bodies, terminal presentation (`typer.echo`), interactive prompting (`_collect_metadata` `:204`, `typer.prompt`), `fail()` (`:249`) which prints `Vouchreel: …` and raises `typer.Exit`, TTS option parsing helpers (`_parse_cli_tts` `:765`, `_parse_option_value` `:734`, `_parse_cli_lexicon` `:754`), narration text-formatting, and the idempotent `render_project`/`verify_project`.
- **Terminal-coupled (not directly reusable):** command bodies, `_collect_metadata` interactive prompts, `record`'s `while True: session.wait_for_interactions()` + `KeyboardInterrupt` loop (`cli.py:451-470`), `_parse_cli_tts` (CLI option grammar), all terminal output formatting, `fail()`.
- **Reusable engine logic (not terminal-coupled):** everything in the non-`cli.py` modules, plus `render_project`/`verify_project` themselves (they do not call Typer).
- `doctor` builds a synthetic `Project` when no path is given (`cli.py:422-425`), then calls `doctor.run_checks`, `tts_diagnostics`, `optional_engine_diagnostics` and prints `format_diagnostic` output.

### 2.5 Project configuration and artefact management [Verified]

**Canonical project** = one YAML file (e.g. `workflow.yaml`), typically with `branding.yaml` referenced by `branding:` string (`config.py:173-176`) and a folder holding relative assets.

- Loading: `config.load_project` (`config.py:167`) — reads YAML via `yaml.safe_load`, resolves a relative `url` to a `file://` URI, resolves `branding` string to a sibling YAML, resolves `branding.font_file`, `audio.background`, `action.narration` relative to the project directory, and stores the source path in `__dict__["_source_path"]` (`:188`). Accessor: `project_source_path` (`:192`).
- Serialization: `dump_project` (`:198`) re-validates and emits deterministic YAML via `yaml.safe_dump(sort_keys=False)`.
- Saving: `save_project` (`:215`) **refuses to overwrite** an existing file (`FileExistsError`). There is no `update_project`/atomic replace.
- **Round-trip caveat [Verified]:** because `load_project` writes resolved absolute paths into `branding.font_file`, `audio.background`, `action.narration` and a `file://` URI for relative `url`, any GUI that loads, edits and re-saves via `dump_project` would persist absolute paths and lose portability. A path-preserving save path is a required GUI service concern.
- Sidecars and generated artefacts:
  - Narration: `narration/script.yaml` (`narration_script.script_path` `:564`), `narration/approval.json` (`:569`), `narration/audio.json` manifest, `narration/step-NN/*` audio, `narration/plan.json`, `narration/preview.m4a` (`narration_alignment.plan_path` `:74`, `preview_audio_path` `:83`), staging under `narration/.staging` (`narration.py:52`).
  - Render output (fresh, must be empty): `walkthrough.mp4`, `walkthrough.srt`, `keyframes/`, `events.jsonl`, `report.json`, `visual-report.json`, raw video, logs (README `:144-152`).
  - Recording output: `events.jsonl` in a recording directory (`cli.record`, `recording.py:212`).
- Locking/concurrency: no file locks anywhere; some narration writes are atomic (`_atomic_write_text` in `narration_script.py`, `narration_alignment.py`, `narration.py`), others (e.g. `save_project`, `render_project` writing `report.json` in the CLI) are plain writes.

### 2.6 Recording lifecycle [Verified]

- `vouchreel/recording.py:133` `RecordingSession(directory, start_url, *, headless=False, browser_channel=None, timeout_ms, viewport_width, viewport_height, max_text)`:
  - `start()` (`:182`) launches visible browser via `sync_playwright`, adds an init observer script, exposes `__vouchreel_record`, creates an `EventLog` at `directory/events.jsonl`, navigates, aligns the clock.
  - `wait_for_interactions()` (`:237`) just dispatches Playwright callbacks for 500 ms — the CLI calls it in a loop and stops on `KeyboardInterrupt` (`cli.py:451-470`).
  - `stop()` (`:241`) flushes values and closes browser/context/playwright.
  - Context-manager support (`:286-291`).
  - Emits interaction events (`interaction_clicked`, `interaction_text_entered`, `interaction_selected`, `interaction_navigated`) plus session lifecycle events (`recording_started`, `recording_stopped`).
- **Important constraint [Verified in source]:** the module uses Playwright's **synchronous** API. `RecordingSession` must be driven from a thread without a running asyncio event loop; the CLI does not expose a non-blocking stop signal other than Ctrl+C.
- Candidate aggregation: `candidates.aggregate_log`/`aggregate_events` (`candidates.py:480`, `:424`) → `CandidateWorkflow` (`:175`) with editable methods (`edit_selector`, `edit_value`, `edit_url`, `edit_action`, `remove_step`, `reorder_steps`, `mark_resolved`, `add_step`; `:196-271`). Conversion to a project: `candidate_workflow_to_project` (`:541`) needs `ProjectMetadata` (`:523`: url, opening/closing titles+subtitles, optional branding name). Only `inspect` (read-only terminal output) and `generate` (with required metadata via CLI flags or prompts) are exposed as commands.

### 2.7 Presentation pipeline [Verified]

- Presentation data lives in the strict `Project` model: `Visuals` (`config.py:123`), `Action` fields `caption`, `chapter`, `cues` (`CaptionCue` `:44`), `annotations` (`Annotation` `:64`), `zoom`, `transition`, `pause`, `highlight`, `keyframe`, `observe`, `narration`, `narration_offset` (`:90-112`).
- Planning/preview math (pure functions, reusable):
  - `camera.py`: `framing_box`, `fit_zoom`, `crop_rect`, `camera_shots`, `camera_keyframes`, `zoom_expressions`.
  - `annotations.py`: `annotation_windows` (`:65`), `camera_state_at` (`:114`), `crop_at` (`:129`), `map_box_to_output` (`:152`), `place_annotation` (`:179`), `annotation_track` (`:225`).
  - `render.py`: `scenes_from` (`:155`, needs capture events), `hold_scenes` (`:167`), `plan_captions` (`:336`), `plan_annotations` (`:419`), `diagnose` (`:592`), `export_subtitles` (`:473`).
- These are computation helpers; there is no visual preview renderer. Cards are rendered with Pillow (`make_card` `:556`). All final composition is FFmpeg filter graphs.

### 2.8 Narration pipeline [Verified]

- Script & approval (AN-1/AN-2/AN-3): `narration_script.py` — `NarrationScript` (`:501`), `ScriptSegment` (`:431`), `NarrationApproval` (`:531`), `TtsConfig` (`:206`), `create_tts_config` (`:327`), `draft_project_script` (`:1263`), `import_user_script` (`:1375`), `load_script`/`write_script` (`:613`/`:608`), `approve_script` (`:902`), `check_approval` (`:942`), `review_script` (`:1422`, returns a JSON-ready payload), `approval_blockers` (`:860`).
- Audio synthesis/import: `narration.py` — `narrate_project` (`:102`, legacy explicit-provider path), `import_audio` (`:526`, returns `ImportAudioResult`), `synthesize_project` (`:847`, returns `SynthesizeResult`; approval-gated, atomic staging, cache via `narration/audio.json`), `AudioManifest` (`:284`), `narration_text` (`:60`).
- Alignment/preview: `narration_alignment.py` — `build_managed_plan` (`:343`), `preflight_managed_narration` (`:559`), `is_managed_project` (`:774`), `preview_narration` (`:784`, timing-only capture + `plan.json` + optional `preview.m4a`), `render_preview_audio` (`:735`).
- Engines: `tts.py` — `SapiTtsProvider` (`:178`), `list_sapi_voices` (`:145`); `tts_sherpa.py` — sherpa/Kokoro provider (`synthesize` `:422`) driven by model dir/speaker id/lexicon in approval.
- **Verified:** approval is hash-bound to script speech content and workflow identity (`check_approval`), so any GUI edit that changes script text or workflow invalidates approval and requires re-approval. This is intended behaviour and must be surfaced in the GUI.

### 2.9 Verification pipeline [Verified]

- `verification.build_verification_report` (`:477`) — pure deterministic report builder from project + events; `write_verification_report` (`:913`).
- `cli.verify_project` runs `PlaywrightCapture(verification=True)`, builds and writes `verification-report.json`; `cli.verify` exits nonzero when status ≠ `PASS`.
- Report includes step/assertion statuses, observations, warnings, execution-stop metadata (`docs/architecture.md:218-250`, README `:95`).

### 2.10 Rendering pipeline [Verified]

- `render.FFmpegRenderer.render` (`:789`):
  - derives scenes from capture events, computes durations, builds managed narration plan if `narration/script.yaml` exists (`render.py:816-855`), otherwise `plan_render_audio`,
  - exports subtitles, builds cards with Pillow, runs FFmpeg via `run_ffmpeg` (`:93`, `subprocess.run` — blocking, no progress, no process handle returned),
  - writes `visual-report.json`; `validate_output` (`:988`) decodes/validates the MP4.
- `cli.render_project` enforces: output directory must be **empty** (`cli.py:111-112`), preflights managed narration (`:114-121`), writes optional `resolved-project.json`, then capture → render → validate and reads `visual-report.json`.
- `doctor.ffmpeg_checks`/`browser_diagnostic`/`font_diagnostic`/`tts_diagnostics`/`optional_engine_diagnostics`, surfaced through `run_checks` (`doctor.py:836`), are reusable preflight checks (`Diagnostic` `:37`, `format_diagnostic` `:44`).

### 2.11 Reuse boundary summary [Verified]

| Area | Reusable business logic | Coupled to CLI/terminal |
|---|---|---|
| Config | `config` models/load/dump | `init` template text; interactive prompts in `generate` |
| Orchestration | `render_project`, `verify_project` (in `cli.py`) | `fail()`, echo formatting, exit codes |
| Recording | `RecordingSession` | `record` Ctrl+C polling loop |
| Candidates | `CandidateWorkflow` edit APIs, aggregation, conversion | `inspect`/`generate` output and metadata prompting |
| Presentation | `camera`, `annotations`, `render` planning/diagnose | none (no CLI editing commands) |
| Narration | `narration_script`, `narration`, `narration_alignment`, `tts`, `tts_sherpa` | `_parse_cli_tts`, TTS option grammar, `narrate`/`narration` echo output |
| Verification | `verification` builder/writer | `verify` exit code / output |
| Rendering | `FFmpegRenderer`, `validate_output`, `run_ffmpeg` | `render` output dir enforcement and `report.json` write |
| Diagnostics | `doctor` checks | printing |

---

## 3. Existing UI capability audit [Verified]

| Capability searched | Result | Evidence |
|---|---|---|
| Desktop GUI toolkit (tkinter, PyQt, PySide, wx, pywebview, Qt) | **None** | grep over `vouchreel/` returns no matches; no dependency in `pyproject.toml` |
| Web frontend (React/Vue/Svelte/HTML app for Vouchreel) | **None** | only `examples/sample/index.html`, which is the *target demo application* used by the bundled example |
| Local web server / HTTP API (flask, fastapi, uvicorn, http.server) | **None** | no matches in `vouchreel/` |
| WebSocket / local IPC | **None** | no matches |
| Electron / Tauri / Node | **None** | no `package.json`, no `src-tauri`, no JS tooling |
| Browser-based UI | **None** | `webbrowser` is not imported |
| Preview interface | **None visual** | `narration preview` writes a timing plan and audio-only `preview.m4a`; no frame/video preview API |
| Visual/annotation editing tool | **None** | editing only via YAML or Python model construction |
| Audio playback | **None** | no `winsound`, `playsound`, audio device code |
| Browser automation | **Yes** — target only | `browser.py` `PlaywrightCapture` records/executes the *target* web app; `recording.py` observes user interaction in a real browser |
| Rendered walkthrough output | **Output only** | `walkthrough.mp4`/`.srt`, reports; not an application UI |
| Internal preview/debug | **Files only** | `exploration.json` (`explore`), `events.jsonl`, `visual-report.json`, `verification-report.json`, `report.json` |
| Previous experimental GUI | **None found** | no branch artifacts, no docs mention in `docs/milestones` or `docs/archive` |
| UI-related dependencies/config | **None** | `pyproject.toml` dependencies are CLI/engine only |

**Conclusion [Verified]:** A GUI would be a greenfield application surface. There is nothing to adopt or migrate; the existing engine is the asset.

---

## 4. Capability-to-GUI mapping

Legend: **Reuse** = existing function usable as-is; **Wrap** = reusable but needs a thin application boundary (job/progress/result shaping); **New** = missing capability.

| GUI activity | Existing backend capability (exact) | CLI exposure | Relevant modules | Reuse / Wrap / New | Required boundary or missing function | Complexity |
|---|---|---|---|---|---|---|
| Project creation | `config.save_project` (refuses overwrite), `init` starter template, `example.export_example` | `init`, `example` | `config.py`, `cli.py` (`init`), `example.py` | Wrap | Template is an inline string in `cli.init`; no "new project from template" API without overwrite; no project catalogue/recent list | Low |
| Project open/list/validate | `config.load_project`, Pydantic validation | `validate`, `doctor` | `config.py`, `doctor.py` | Reuse | File-picker/open service, recent projects, project identity (folder vs YAML) | Low |
| Project save after edits | `config.dump_project` only; `save_project` refuses overwrite; `load_project` absolutises paths | — (edit YAML by hand) | `config.py` | New boundary | Path-preserving atomic write/replace API; conflict detection; dirty-state tracking | Medium |
| Start/stop recording | `RecordingSession.start/stop/wait_for_interactions`, context manager | `record` (Ctrl+C loop) | `recording.py`, `events.py`, `browser.py` helpers | Wrap | Worker thread management, non-blocking stop signal, live event progress, session listing, error surface for browser launch failures | High |
| Workflow inspection | `aggregate_log`, `CandidateWorkflow.list_steps`, `_value_summary`, `validation_errors` | `inspect` | `candidates.py` | Wrap | Structured review payload; UI needs per-step ready/pending, reasons, value redaction | Low–Medium |
| Workflow editing | `CandidateWorkflow` edit methods (in-memory); `Project`/`Action` Pydantic models | none (Python API only) | `candidates.py`, `config.py` | Wrap | No persistence for candidate workflow; no edit/undo/validation API for a `Project`; save path issue above | Medium–High |
| Generate project from recording | `candidate_workflow_to_project`, `ProjectMetadata` | `generate` (flags or prompts) | `candidates.py` | Wrap | Metadata collection as a form; non-interactive error path already exists | Medium |
| Evidence inspection | `read_events`, `events.jsonl`, `verification-report.json`, `report.json`, `visual-report.json`, keyframe screenshots | produced files | `events.py`, `verification.py`, `render.py`, `candidates.py` | Wrap | No evidence browser; UI must render JSONL and images | Medium |
| Callout / annotation editing | `Action.cues`, `Action.annotations`, `CaptionCue`, `Annotation`, strict model validation; preview math in `annotations.py` | none | `config.py`, `annotations.py` | Wrap | Field-level validation and editing UI; annotation timing relative to scene | Medium |
| Camera & transition controls | `Action.zoom/transition/pause`, `Visuals` fields; `camera.py`, `annotations.camera_state_at`, `crop_at` | none | `config.py`, `camera.py`, `annotations.py` | Wrap | UI sliders/inputs; optional approximate preview from math | Medium |
| Narration script draft | `draft_project_script`, `import_user_script`, `write_script` | `narration draft` | `narration_script.py` | Reuse/Wrap | `--force` overwrite semantics; import from text | Low |
| Narration script review | `review_script` (JSON-ready payload), `check_approval` | `narration review --json` | `narration_script.py` | Reuse | Payload already structured | Low |
| Narration script editing | `NarrationScript`/`ScriptSegment` Pydantic models, `write_script` (atomic overwrite), `load_script` | none (edit YAML) | `narration_script.py` | Wrap | Validation, mapping errors, approval invalidation messaging | Medium |
| Narration approval | `approve_script`, `approval_blockers`, `create_tts_config`, `check_approval` | `narration approve` | `narration_script.py` | Reuse | TTS config construction currently via CLI-only helpers; GUI must build `TtsConfig` itself | Medium |
| Voice selection | SAPI: `tts.list_sapi_voices`; sherpa: explicit model dir/speaker id/lexicon (no enumerator) | `narration approve --engine …` | `tts.py`, `tts_sherpa.py`, `narration_script.py` | Wrap | Sherpa speaker enumeration absent; SAPI voice list is blocking (engine init) and optional dependency | Medium |
| Narration synthesis | `synthesize_project` (approval-gated, atomic, cached), `SynthesizeResult` | `narration synthesize` | `narration.py` | Wrap | Blocking; progress not reported; cancellation not supported; per-segment results available | High |
| Uploaded audio import | `import_audio`, `ImportAudioResult` | `narration import-audio` | `narration.py` | Reuse | File picker; already returns structured result | Low |
| Audio playback & review | No playback; `preview_narration` renders `preview.m4a` + `plan.json`; per-segment audio files exist under `narration/step-NN/` | `narration preview` | `narration_alignment.py`, `audio_probe.py` | New (playback) / Wrap (preview) | Frontend/audio playback; preview requires timing-only browser capture (slow, browser required) | Medium–High |
| Presentation preview | No visual preview API; render-time math helpers exist | `render` only | `render.py`, `annotations.py`, `camera.py`, `audio.py` | New boundary | Either play last render, or add a still/frame preview service, or approximate overlays in UI (fidelity decision) | High |
| Verification | `verify_project`, `build_verification_report` | `verify` | `verification.py`, `cli.py` | Reuse/Wrap | Blocking capture; structured report already exists | Medium |
| Rendering & export | `render_project` → `PlaywrightCapture` → `FFmpegRenderer` → `validate_output` | `render` | `render.py`, `browser.py`, `cli.py`, `narration_alignment.py` | Wrap | Empty-dir requirement, run-folder creation, progress (only capture events file available), cancellation, failure recovery | High |
| Prerequisites diagnostics | `doctor.run_checks`, `tts_diagnostics`, `optional_engine_diagnostics`, `Diagnostic` | `doctor` | `doctor.py` | Reuse | Present as structured checklist (has status/message) | Low |
| Progress reporting | No callbacks; `events.jsonl` grows per step during capture; FFmpeg is `subprocess.run` | none | `render.py`, `browser.py`, `events.py` | New boundary | Job/event stream, step-level capture progress, subprocess progress/cancel | High |
| Error handling | Exceptions from engine; `doctor.Diagnostic`; `safe_step_error` closed codes in events; CLI `fail()` | `fail()` prints and exits | all | New boundary | Structured error payloads (category, message, remediation, retryable); do not leak tracebacks by default | Medium |
| Explore selectors | `browser.explore` writes dict | `explore` | `browser.py`, `cli.py` | Wrap | Structured result is already a JSON-able dict; file output only | Low–Medium |

---

## 5. Architecture options comparison [Proposed]

Criteria: Windows compatibility, packaging/install, Python process lifecycle, frontend↔backend communication, recording/browser automation compatibility, audio playback, preview performance, file access, security, maintenance, distribution size, extensibility.

| Criterion | A. Python-native desktop (PySide6/Qt) | B. Python backend + React/TS frontend + local API (WebView2 shell) | C. Tauri shell + Python backend (sidecar) | D. Electron + Python backend |
|---|---|---|---|---|
| Windows compatibility | Excellent (Qt6) | Excellent (WebView2 is present on Win10/11) | Excellent (WebView2) | Excellent |
| Packaging / install | Single PyInstaller/briefcase build; Qt licence (LGPL) | Python app + bundled static web assets; Node at build time; WebView2 dependency | Rust toolchain + Python sidecar bundling; smallest binaries | Largest; Node/Chromium bundled |
| Python process lifecycle | In-process; simple | Backend owns loopback server; single process; shutdown tied to app | Sidecar process managed by Tauri shell; more lifecycle code | Sidecar: extra install path, firewalls, orphan processes |
| Frontend↔backend comms | Direct Qt signals/slots; no IPC | HTTP/JSON + SSE/WebSocket; easy to test, inspect; must secure | Tauri commands invoke sidecar via HTTP or stdio | HTTP/WebSocket to sidecar |
| Recording/browser automation | Must run Playwright sync in a worker thread (not the Qt GUI thread) | Backend worker thread/queue; avoids UI thread entirely | Same backend sidecar; stdout/HTTP relay | Same |
| Audio playback | Qt Multimedia (H.264/AAC via system codecs) | HTML5 `<audio>`/`<video>` (reliable, hardware-accelerated) | WebView2 media | Chromium media |
| Preview performance | Qt video widget adequate | WebView2 video adequate; overlays via DOM/CSS | WebView2 adequate | Chromium adequate; heavy |
| File access | Direct | Backend only; frontend never touches disk | Backend sidecar only | Multiple surfaces need hardening |
| Security | No network surface | Loopback-only HTTP is a local attack surface; bind 127.0.0.1, per-launch token, strict origin check | Smallest attack surface if stdio | Larger (Node surface) |
| Maintenance | One language; more bespoke UI code | Two languages/toolchains; richer UI ecosystem for a media editor | Three toolchains (Python/Rust/TS); highest ongoing burden | Two toolchains; common but heavy |
| Distribution size | Large (Qt ~80–150 MB) | Moderate: Python + Playwright + ffmpeg roughly dominates; web assets tiny | Smallest frontend; Python sidecar still large | Very large (~150 MB+) |
| Extensibility | Good within Qt | Best: an HTTP/JSON service is reusable for MCP/future automation | Good but Tauri-specific | Good but Electron-specific |

**Option A notes.** Smallest conceptual change for the current single-language, Windows-only product; no HTTP surface; one process. UI development for a timeline/annotation editor is slower and less portable; Qt multimedia depends on system codecs; bundling PySide6 with Playwright browsers and FFmpeg must be validated.

**Option C notes.** Best runtime size and Windows integration, but requires Rust; the Python backend becomes an external sidecar that a Tauri app must start, monitor and terminate; adds packaging complexity disproportionate to the team's current Python-only toolchain.

**Option D notes.** Avoid. Electron is heavy, adds a second Node runtime and Chromium while the app already ships WebView2-available Windows; its only advantage (mature UI tooling) is available through Option B.

**Option B notes.** It introduces the only thing the codebase currently lacks — a stable application-facing service boundary — and makes progress/cancellation naturally expressible as streaming job events. It allows a rich editor (step list, inspector, timeline) and native media playback in a WebView2 shell. Cost: Node build chain, HTTP security hardening, two languages.

---

## 6. Recommended GUI architecture [Proposed]

**Adopt Option B**, delivered as:

1. **Service layer (new, small):** a new package (e.g. `vouchreel/app/`) exposing JSON-serialisable operations over existing engine functions:
   - project operations (open/create/validate/save/template),
   - job operations (recording, verify, render, narration preview/synthesis) with progress events and cancellation,
   - read models (project view, workflow steps, evidence, diagnostics, review payloads).
   - The service layer wraps existing functions; it must not duplicate engine logic and must not change CLI behaviour.
2. **Local server:** loopback-only (`127.0.0.1`) HTTP JSON API with a streaming channel (SSE or WebSocket) for job progress. Security: random per-launch session token in header, strict `Origin`/`Host` checks, no CORS wildcard, no arbitrary provider-import endpoints exposed by default, no network binding beyond loopback.
3. **Desktop shell:** embedded WebView2 window via `pywebview` (or an app-owned browser window during development). The web frontend is static build output served by the backend. If pywebview proves unreliable for media, fall back to the user's default browser against the loopback server (decision §12).
4. **Frontend:** React + TypeScript (or the team's preferred typed web framework) for the workspace shell, step editor, inspectors and media players; HTML5 `<video>`/`<audio>` for playback.
5. **Job model:** a single job manager in the Python backend runs blocking engine calls on worker threads (Playwright sync API stays out of the asyncio loop; capture/render run in their own worker thread), emits progress from the file events already produced (`events.jsonl` for capture; stage markers around render) and supports best-effort cancellation (stop flag checked between stages; for FFmpeg, a change to `run_ffmpeg` to support a cancellable process handle is a small, additive wrapper — see §8).
6. **Project persistence:** a narrow `write_project` service that (a) writes atomically, (b) preserves relative paths for assets that were loaded relative, and (c) updates the existing file in place rather than using the no-overwrite `save_project`.

**Why not simply put buttons on CLI commands?** Because the CLI cannot express live progress, cancellation, in-place editing, structured validation or preview. The service boundary above is the smallest bridge that gives the GUI those capabilities without refactoring the engine.

**Trade-off acceptance.** If the product owner prefers zero new toolchains over the richer editor, Option A (PySide6) remains viable with the same service-layer design (the service layer is shell-agnostic). No engine change is needed either way.

---

## 7. Proposed product information architecture [Proposed]

**Model: one application window with one persistent project session and a stage rail.** The six candidate workspaces are **workspaces (routes) inside one shell**, not separate windows and not a forced step-by-step wizard. A project stays loaded while navigating; a shared left **step navigator** (workflow steps + status) is present in the editing workspaces; a **readiness rail** shows the five production stages and which are complete/stale.

Workspaces:

1. **Project Dashboard** — open/create/example; recent projects; project summary (name, URL, step count, last render, narration status); prerequisite check (`doctor`) as a compact checklist.
2. **Recording Studio** — start a session (URL, browser channel/viewport), record controls (Start/Stop), live captured-event list, session history; then "Review recording" hands to Workflow Editor.
3. **Workflow Editor** — ordered step list (action, selector, readiness, reasons), per-step inspector with tabs: Action, Caption/Cues, Callouts (annotations), Camera (zoom/transition/pause), Assertions, Narration binding; project-level tabs: Branding, Opening/Closing cards, Visuals defaults, Audio. Evidence drawer per step (source events, keyframe, verification outcome).
4. **Narration Studio** — select recording/project; draft or import script; segment-by-segment editor with status/reasons/provenance; approval panel (engine, voice, options) with validity state; synthesize; per-segment and mixed preview playback.
5. **Presentation Preview** — player for the current/last render with timeline scrub; stage markers for steps and captions; warnings from `visual-report.json`; (later) a still-frame preview from camera/annotation math.
6. **Export Workspace** — preflight (doctor, narration approval state, empty-run handling), render options, progress (capture step N/M, render stage), result summary (steps/assertions passed, validation, warnings), open output folder.

**Visibility rules.** Without overwhelming the user:
- Advanced fields (visuals defaults, capture semantics, `context_selector`, transition/easing, provider import specs, Kokoro model dir/lexicon) live behind an "Advanced" disclosure.
- The readiness rail surfaces *missing/blocked* states with one-click navigation to the blocking workspace, rather than disabling unrelated work.
- All editing writes go through a single project state with an explicit Save and dirty indicator; validation errors are attached to the failing field.
- Approval staleness and render freshness are shown as badges, never silently accepted.
- The GUI must never require the user to see or edit YAML for the ordinary flows listed in the brief; a "project files" affordance can still show paths (useful for support).

**Stage gating that is not a wizard.** A new user can press "Create project" and is offered a guided path (record → review → present → narrate → preview → export); a returning user opens any workspace directly.

---

## 8. Architecture gaps and risks [Verified facts; proposed mitigations marked]

| Gap / risk | Verified evidence | Impact on GUI | Proposed mitigation (minimal) |
|---|---|---|---|
| No application service layer | Only commands in `cli.py`; orchestration functions live in `cli.py` | GUI would import Typer module and re-implement orchestration | Add `vouchreel/app/` wrapper that calls `render_project`, `verify_project` and the pure modules; no engine edits |
| No job model / progress / cancellation | `subprocess.run` in `render.run_ffmpeg`; blocking Playwright capture; no callbacks anywhere (grep found none) | Long operations freeze a UI thread and cannot be stopped | Worker threads + job manager with event stream; capture progress from `events.jsonl` growth; add a cancellable FFmpeg wrapper option (additive) |
| Recording lifecycle tied to Ctrl+C | `cli.record` loop (`cli.py:451-470`); `wait_for_interactions()` poll | GUI needs Start/Stop buttons and live feedback | Drive `RecordingSession` from a worker thread; stop() from a control message; poll on the worker |
| Playwright sync API thread affinity | `recording.py` and `browser.py` use `sync_playwright()` | Running it on an asyncio loop thread fails | Keep all Playwright calls on dedicated worker threads; never on the HTTP server event loop |
| Cannot persist edited project | `save_project` raises if exists; `load_project` absolutises paths | Editing would either fail to save or produce absolute-path YAML | Add path-preserving atomic write/replace (service-level); keep `save_project` unchanged for CLI |
| No candidate review persistence | `CandidateWorkflow` edits are in-memory; no loader/serializer other than `to_dict` | Review work would be lost | Provide a UI-side reviewed workflow payload persisted by the app layer (JSON) or directly convert to project on save; needs decision |
| Preview requires full render | No visual preview API; `narration preview` requires timing-only browser run | "Preview the complete walkthrough" is slow and may need a browser | Initial release: play last rendered MP4; optional still/frame preview based on existing `camera_state_at`/`crop_at`; decide fidelity |
| Audio playback absent | no playback code | Narration review needs playback | Frontend HTML5 audio; per-segment files already exist; mixed preview requires `preview_narration` |
| Sherpa voice enumeration absent | `tts_sherpa.py` takes numeric `speaker_id`; only SAPI has `list_sapi_voices` | Voice picker incomplete for Kokoro | Document numeric speaker ID input + model validation via `create_tts_config` |
| Approval invalidation on edit | `check_approval` hashes script speech + workflow identity | Editing text/steps silently makes approval stale | Surface `stale` state prominently with one-click re-approve |
| Empty-output-dir requirement | `render_project` raises if output dir not empty (`cli.py:111-112`) | Re-render to same folder fails | Job manager creates a fresh run directory per render and selects it in the UI |
| No structured error contract | Engine raises assorted exceptions; `fail()` prints; `Diagnostic` exists separately | UI cannot classify/act on errors | Service boundary converts exceptions to `{category, message, remediation, retryable}` using existing closed codes where available |
| Concurrent file access | No locks; plain writes in `save_project`/`report.json`; some atomic writers | Double-click/save races, two windows | One app instance / per-project lock in service layer; atomic writes (some already present) |
| Rendering failure recovery | Fail-fast; no resume of partial `output` | A failed render leaves a non-empty dir that blocks retry | New run directory per attempt; surface `report`/`visual-report` and failure screenshot (`failure.png` from capture) |
| Packaging | Pure Python wheel; Playwright browser + FFmpeg are external; no PyInstaller config | Shipping a GUI needs asset/browser/ffmpeg strategy | Decide runtime packaging; verify Playwright channel/Chromium, FFmpeg, optional TTS extras |
| Provider import specs execute code | `providers.py` docstring: explicit import specs run trusted code, no sandbox | A GUI input for provider spec would be a code-execution field | Do not expose provider import specs in the ordinary GUI; hide behind Advanced + warning, or omit from initial release |
| Security of local API | No local API exists yet | Loopback HTTP can be abused by local processes | Bind 127.0.0.1 only, per-launch token, origin checks, no arbitrary file-path writes outside projects |
| Narration preview runs browser | `preview_narration` uses `PlaywrightCapture(timing_only=True)` | Preview feels slow; browser dependency | Cache the timing plan; indicate wait; consider reuse of the latest capture events for planning (proposed) |
| Verification report may be large | Report is deterministic JSON; no UI viewer | Evidence visibility | Summary-first UI with lazy detail; reuse existing report shape |

**Explicitly not recommended:** rewriting the orchestration, splitting the flat package, introducing a generic plugin system, or changing the engine's provider/event contracts for GUI convenience.

---

## 9. Proposed implementation milestones [Proposed]

Complexity: S ≤ 3 days, M ≤ 1 week, L ≤ 2 weeks, XL > 2 weeks (rough, dependent on packaging choice).

| Slice | Scope | Depends on | Complexity |
|---|---|---|---|
| **GUI-1 — Shell and project management** | App shell (backend + frontend + WebView), project catalogue/recent, open/validate/create from template, path-preserving save, diagnostics view, no long-running jobs yet | Tech decision (§12) | M |
| **GUI-2 — Workflow inspection and editing** | Read project into structured model; step list; per-step Action/Caption/Cues/Annotations/Camera/Assertion editors; project Branding/Cards/Visuals; inline validation; explicit save | GUI-1 | M–L |
| **GUI-3 — Render and export with progress** | Create fresh run dir; run `render_project` as a job; capture step progress from `events.jsonl`; stage progress; cancellable; result summary + open output; retry | GUI-1, GUI-2 (for editing) | L |
| **GUI-4 — Evidence and verification** | View `events.jsonl`/keyframes per step; run `verify_project`; show verification report incl. stop metadata | GUI-2/3 | M |
| **GUI-5 — Recording Studio** | Start/stop `RecordingSession` from worker thread; live event list; session history; candidate review; metadata form; generate project | GUI-2 | L (threading/lifecycle) |
| **GUI-6 — Narration Studio** | Draft/import script; segment editor; review payload; approval (SAPI voice list, sherpa fields, options); synthesize; uploaded audio import; per-segment playback; preview_m4a | GUI-2, GUI-4 | L–XL |
| **GUI-7 — Presentation Preview** | Play last render with step/caption timeline; surface visual-report warnings; optional still-frame preview from camera/annotation math | GUI-3 | M–L |
| **GUI-8 — Integration, usability and packaging** | End-to-end guided flow; error states; accessibility; packaging/bundling validation (Playwright, FFmpeg, TTS extras); regression of CLI | all | L |

**Smallest usable milestone.** GUI-1 + GUI-2-lite + GUI-3: open/create a project, inspect and minimally edit steps, render with progress and review the result. This delivers immediate value without recording or narration and de-risks the hardest integration (Playwright capture + FFmpeg as jobs). A valid alternative smallest milestone is GUI-1 + a "run existing project and view output" read-only flow if editing is deferred.

**Path to complete release.** GUI-1 → GUI-2 → GUI-3 → GUI-4 → GUI-5 → GUI-6 → GUI-7 → GUI-8. Each slice leaves the CLI untouched and independently shippable.

---

## 10. Reusable components and modules [Verified]

| Component | Path / symbols | Reuse notes |
|---|---|---|
| Project model & validation | `vouchreel/config.py` — `Project`, `Action`, `Visuals`, `Branding`, `Card`, `Annotation`, `CaptionCue`, `Assertion`, `load_project`, `dump_project`, `project_source_path` | Strict validation reusable; `save_project` and path absolutisation need service wrappers |
| Orchestration entry points | `vouchreel/cli.py` — `render_project`, `verify_project` | Reusable from Python; expose via service layer |
| Capture providers | `vouchreel/browser.py` — `PlaywrightCapture` | Sync Playwright → worker thread |
| Recording | `vouchreel/recording.py` — `RecordingSession` | Start/stop/wait on worker thread; events already persisted |
| Events | `vouchreel/events.py` — `EventLog`, `read_events`, `Event` | Progress tailing + evidence view |
| Candidate workflow | `vouchreel/candidates.py` — `aggregate_log`, `CandidateWorkflow`, `candidate_workflow_to_project`, `ProjectMetadata`, `validation_errors` | Edits in memory; conversion reusable |
| Presentation math | `vouchreel/camera.py`, `vouchreel/annotations.py` — `camera_state_at`, `crop_at`, `place_annotation`, `camera_keyframes` | Basis for optional frame preview |
| Render planning | `vouchreel/render.py` — `scenes_from`, `hold_scenes`, `plan_captions`, `plan_annotations`, `diagnose`, `FFmpegRenderer`, `validate_output` | Reusable; `run_ffmpeg` needs a cancellable path for GUI |
| Narration script | `vouchreel/narration_script.py` — draft/review/approve/check functions, `NarrationScript`, `TtsConfig` | Review payload is JSON-ready |
| Narration audio | `vouchreel/narration.py` — `synthesize_project`, `import_audio`, `SynthesizeResult`, `ImportAudioResult`, `narrate_project` | Approval-gated, atomic; blocking |
| Narration alignment/preview | `vouchreel/narration_alignment.py` — `preview_narration`, `build_managed_plan`, `is_managed_project`, `preflight_managed_narration` | Audio-only preview; timing capture cost |
| TTS engines | `vouchreel/tts.py` (`list_sapi_voices`, `SapiTtsProvider`), `vouchreel/tts_sherpa.py` | SAPI enumeration available; sherpa not enum |
| Verification | `vouchreel/verification.py` — `build_verification_report`, `write_verification_report` | Structured report reusable |
| Diagnostics | `vouchreel/doctor.py` — `run_checks`, `tts_diagnostics`, `optional_engine_diagnostics`, `Diagnostic` | Preflight checklist |
| Audio probing | `vouchreel/audio_probe.py` | Duration/codec validation for UI display |
| Interfaces | `vouchreel/interfaces.py` | Contracts to preserve |
| Sample project | `vouchreel/example.py` (`export_example`), `examples/` | Template for "new project" |

---

## 11. Explicit non-goals

- No source-code, test, config or dependency changes in GUI-0; no GUI implementation or scaffolding.
- No LLM integration (AN-4 remains cancelled).
- No mandatory caption workflow (AN-6 remains deferred).
- No changes to recording, rendering, verification or narration engine behaviour; no refactoring of existing modules beyond additive service wrappers.
- No removal or behaviour change of existing CLI commands; the CLI stays a first-class secondary interface.
- No cloud, remote, authentication or multi-user features.
- No plugin discovery/registry or arbitrary provider selection in the GUI.
- No cross-platform commitment beyond the current Windows target in this milestone.
- No live in-app re-implementation of the FFmpeg renderer as a preview engine in the first slices.

---

## 12. Open decisions requiring product-owner approval

1. **GUI technology.** Approve Option B (Python service + React/TS + WebView2) or Option A (PySide6 native desktop); this is the largest downstream decision.
2. **Desktop shell.** If Option B: use pywebview/WebView2 vs. system browser window; confirm WebView2 is acceptable as a Windows prerequisite.
3. **Packaging & distribution.** Whether the GUI ships in the same wheel/installer as the CLI, separate installers, and how Playwright browsers, FFmpeg and optional TTS extras are provisioned. Any bundling target (PyInstaller etc.) needs approval.
4. **Project identity.** Is a "project" a single YAML file, or a folder containing `workflow.yaml` + assets? This determines the project catalogue and recent-projects model.
5. **Persistence of candidate review.** Should reviewed recording candidates be persisted (new sidecar) so review can resume, or be converted directly to a project?
6. **Preview fidelity.** For "Preview the complete walkthrough", approve playing the last render only, or invest in a still-frame/overlay preview based on existing math; any semantic preview is out of scope.
7. **GUI exposure of advanced settings.** Which fields are advanced-only (provider import specs, capture semantics, `context_selector`, Kokoro model paths/lexicon, options map)?
8. **Cancellation semantics.** What must be cancellable (recording, capture during render, FFmpeg encode, TTS synthesis) and what is best-effort; failure/recovery expectations for a cancelled render.
9. **Concurrency model.** Single window/instance per project, or support multiple projects opened simultaneously.
10. **Initial-release scope.** Confirm GUI-1 + edit + render is the first usable milestone, and confirm narration/recording studio ordering.
11. **Approval re-approval UX.** When narration text or workflow changes, is stale approval presented as a blocking re-approve prompt or a passive badge?
12. **Provider overrides in GUI.** Allow explicit import-spec providers (trusted code execution) behind an advanced warning, or omit from the GUI entirely.

---

## Completion criteria check

1. *GUI architecture to adopt* — recommended in §6 (Option B), pending decision #1.
2. *Existing functionality reusable* — verified components listed in §2.11 and §10; gaps documented in §4/§8.
3. *Backend interfaces missing* — service/job boundary, project save/replace, preview, progress/cancellation, structured errors (§4, §8).
4. *First GUI implementation slice* — GUI-1 shell + project management (with GUI-2 editing and GUI-3 render as the smallest full usable flow) (§9).
5. *Complete GUI-first experience* — slices GUI-1 through GUI-8 (§9).
