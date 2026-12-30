# Vouchreel

Vouchreel is an evidence-first workflow intelligence platform: it records real Chromium application interactions and turns a declarative walkthrough into a branded, caption-led MP4. All browser automation, storytelling and encoding run locally. No API keys are required.

## Install on Windows

Vouchreel 0.2.0 supports Windows 10/11 with Python 3.12. From the folder containing the downloaded v0.2.0 release files in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .\vouchreel-0.2.0-py3-none-any.whl
```

The source distribution is also available and installs the same files:

```powershell
python -m pip install .\vouchreel-0.2.0.tar.gz
```

Required runtime dependencies (Playwright, Pydantic, PyYAML, Typer and Pillow) are installed automatically. The optional `ffmpeg` extra (`vouchreel[ffmpeg]`) installs `imageio-ffmpeg>=0.5` as an FFmpeg fallback when no system FFmpeg is on `PATH`; the optional `test` extra installs `pytest` for contributors. To install the fallback alongside the wheel without using an extra:

```powershell
python -m pip install .\vouchreel-0.2.0-py3-none-any.whl "imageio-ffmpeg>=0.5"
```

From a source checkout, `python -m pip install -e ".[ffmpeg]"` installs the same optional fallback. If script activation is disabled, run commands through `.\.venv\Scripts\python.exe -m vouchreel` instead.

### Optional neural narration (Kokoro + sherpa-onnx)

The standard installation includes Windows SAPI5 narration support. You can add the optional local neural TTS engine later without reinstalling the base application:

```powershell
python -m pip install "vouchreel[tts-sherpa]"
```

This installs the `sherpa-onnx` runtime only; it does not install Kokoro model files. Kokoro requires user-managed local model assets and explicit speaker and lexicon configuration. It uses no cloud service or API key, and it is never selected automatically in place of SAPI5. See the [Kokoro + sherpa-onnx setup guide](docs/guides/KOKORO_SETUP.md) for model layout, approval commands, diagnostics and troubleshooting.

From a source checkout, `python -m pip install -e ".[tts-sherpa]"` installs the same optional extra.

### Browser setup

The bundled example and the `vouchreel init` starter use locally installed Google Chrome (`browser_channel: chrome`). Install Google Chrome and Playwright's recording FFmpeg component:

```powershell
python -m playwright install ffmpeg
```

To use Playwright-managed Chromium instead, remove `browser_channel: chrome` from the project YAML and install Chromium (this also installs Playwright's FFmpeg component):

```powershell
python -m playwright install chromium
```

If you set `PLAYWRIGHT_BROWSERS_PATH`, use the same value for both `python -m playwright install` and every `vouchreel` command.

### FFmpeg

`vouchreel render` requires an FFmpeg executable with the `zoompan` filter, the `ass`/`subtitles` (libass) subtitle filter, and the `libx264` and `aac` encoders. Install a full FFmpeg build, add its `bin` folder to `PATH`, then open a new PowerShell window so the updated `PATH` is visible. Minimal builds without libx264 or libass cannot render videos.

If system FFmpeg is not available, install the optional fallback with `python -m pip install "imageio-ffmpeg>=0.5"` (or `python -m pip install -e ".[ffmpeg]"` from a source checkout), or point directly to an executable:

```powershell
$env:VOUCHREEL_FFMPEG = "C:\path\to\ffmpeg.exe"
```

`VOUCHREEL_FFMPEG` takes precedence over `PATH` and `imageio-ffmpeg`; the legacy `DEMOFORGE_FFMPEG` environment variable is also recognized.

## Run the bundled example

Copy the packaged example to a new directory:

```powershell
vouchreel example --destination my-example
```

This creates `my-example\workflow.yaml`, `my-example\branding.yaml` and `my-example\sample\index.html` with the workflow's relative paths preserved. The command never writes into the installed package and refuses to overwrite an existing destination; choose a fresh destination if it already exists. The default destination is `vouchreel-example` when `--destination` is omitted. To locate the bundled example directory without exporting it:

```powershell
python -c "from vouchreel.example import example_directory; print(example_directory())"
```

Then validate, diagnose and run the exported example:

```powershell
vouchreel validate my-example\workflow.yaml
vouchreel doctor --project my-example\workflow.yaml
vouchreel explore my-example\workflow.yaml --output output\exploration.json
vouchreel verify my-example\workflow.yaml --output output\verification
vouchreel render my-example\workflow.yaml --output output\my-run
```

The sample application is a self-contained local HTML workspace with task creation, status changes, filtering and search. No server is needed. Open the generated `output\my-run\walkthrough.mp4` in a media player.

`vouchreel verify` runs the workflow in a browser without recording video, rendering or requiring FFmpeg, continues through later assertions and steps after a definitive assertion failure, and writes `verification-report.json` into an initially empty output directory (default `output/verification`); the default capture provider also writes `events.jsonl`. It stops safely on page/browser loss, failed actions or navigation errors and reports the remaining steps and assertions as `UNVERIFIED`. The report is deterministic for the same project and events; it includes sanitized project/URL identity and a SHA-256 project hash, step and assertion statuses, observations, evidence references, warnings and execution-stop metadata. The command exits `0` only for an overall `PASS`; `FAIL`, `UNVERIFIED`, `NOT_ASSERTED`, `OBSERVED` and setup errors exit nonzero. `render` keeps its existing fail-fast behavior and does not require verification.

## Diagnose prerequisites

`vouchreel doctor [--project PATH]` checks local prerequisites and prints a `PASS`, `WARNING` or `FAIL` line for each check, followed by remediation for any problem:

- FFmpeg discovery (explicit environment override, `PATH`, or optional `imageio-ffmpeg`), version, exact executable path, required filters (`zoompan`, `ass`/`subtitles`) and encoders (`libx264`, `aac`).
- A real browser launch and clean close, reporting whether Playwright-managed Chromium or a configured channel such as Chrome is used.
- The configured or default caption font family/file, its Pillow resolution and any fallback.
- Optional narration readiness when narration sidecars are present: SAPI5 voices or configured Kokoro + sherpa-onnx dependency, model directory, model files, lexicon files and speaker ID. Doctor never imports or loads `sherpa-onnx`; it checks dependency availability and local files only. For default SAPI projects it also prints an informational notice about the optional Kokoro + sherpa-onnx engine.

Warnings for optional items, such as an unavailable `imageio-ffmpeg` fallback, a font fallback, or incomplete optional narration assets, do not fail the command. `doctor` exits `0` when required prerequisites pass and nonzero when a required prerequisite fails. `--project` checks that project's `browser_channel` and `branding`; without `--project`, it checks the default Chrome channel and Arial font. `doctor` reports problems but never downloads or installs anything.

### Narration engines

Assisted narration uses an explicit engine recorded in the hash-bound approval:

- **SAPI5 (`sapi`)** — the default on Windows; uses installed Windows voices and requires no model assets.
- **Kokoro + sherpa-onnx (`sherpa`)** — optional local neural synthesis; requires the `vouchreel[tts-sherpa]` extra plus user-managed local model files, an explicit numeric speaker ID and lexicon file(s). No models are downloaded and no cloud service or API key is used.
- **Provider (`provider`)** — explicit third-party `NarrationProvider` escape hatch described below.

Approval and synthesis examples:

```powershell
# Default Windows SAPI5 engine
vouchreel narration approve my-example\workflow.yaml --engine sapi --voice "Microsoft Zira Desktop"
vouchreel narration synthesize my-example\workflow.yaml

# Optional Kokoro + sherpa-onnx engine (files are user-supplied)
vouchreel narration approve my-example\workflow.yaml --engine sherpa --model-dir models/kokoro-int8-multi-lang-v1_1 --speaker-id 3 --lexicon lexicon-us-en.txt
vouchreel narration synthesize my-example\workflow.yaml
```

Missing or invalid sherpa configuration fails clearly and never falls back to SAPI5. See the [Kokoro setup guide](docs/guides/KOKORO_SETUP.md) for installing the extra, obtaining and organising compatible model files, speaker/lexicon configuration and troubleshooting.

### Explicit provider overrides

`render` and `verify` accept optional explicit import specifications for provider injection, using `module:attribute` or `module.attribute`. The target may be an existing provider instance, a no-argument provider class or a no-argument callable factory returning an instance:

```powershell
vouchreel render my-example\workflow.yaml --output output/custom --capture-provider myproviders.capture:Provider --renderer myproviders.render:Renderer
vouchreel verify my-example\workflow.yaml --output output/custom-verify --capture-provider myproviders.verify:Provider
vouchreel narrate my-example\workflow.yaml --provider myproviders.narration:Provider
```

`render` requires `capture` and `render` methods for its capture provider and renderer; `verify` requires `capture`; `narrate` requires `synthesize`. A custom renderer must return the rendered `Path`, create `visual-report.json` in the output directory with `summary`, `warnings` and `notes`, and produce an FFmpeg-decodable 1920×1080, 30 FPS MP4 (optional audio must be AAC) because `render_project` validates it with `validate_output()`. `verify_project` writes `verification-report.json` itself; the capture provider owns `events.jsonl` (the default verification provider writes it, while custom providers must write it if that evidence artifact is required). When options are omitted, the existing defaults are unchanged (`PlaywrightCapture()`, `FFmpegRenderer()` and verification-only `PlaywrightCapture(verification=True)`). There is no plugin discovery, registry or YAML provider-selection field. Explicit specifications execute trusted code with your user privileges and are not sandboxed, so only use modules you trust; invalid specifications fail before output directories are created.

The verified 77.20-second DF-06 demonstration is [output/df06-final/walkthrough.mp4](output/df06-final/walkthrough.mp4). The v0.1.0 baseline is preserved at [output/baseline-v0.1.0/walkthrough.mp4](output/baseline-v0.1.0/walkthrough.mp4). See the [execution and validation report](docs/validation.md) for the actual run evidence and the before/after comparison.

Each render requires an empty output directory and exports:

- `walkthrough.mp4` — 1920×1080, 30 FPS H.264 video.
- `walkthrough.srt` — timed captions including the opening offset.
- `keyframes/` — requested original browser screenshots.
- `events.jsonl` — timestamped step, action, assertion and descriptor events (schema 2).
- `report.json` — decoded output properties and execution counts.
- `visual-report.json` — camera framing, caption fit, card fit, idle time and pacing diagnostics.
- Raw browser recording, caption styling and encoder diagnostic logs.

## Adapt to another application

`vouchreel init` writes a starter project. Change its URL, browser channel, opening and closing copy, branding, and workflow. A relative URL is resolved against the workflow file as a local HTML file. Run `explore` while developing to discover DOM selectors, labels and bounding boxes as structured JSON with an accessibility snapshot.

```yaml
url: http://localhost:3000
browser_channel: chrome
branding:
  name: My product
  accent: "#68E1BA"
  background: "#142B35"
  foreground: "#FFFFFF"
  font: Arial
opening:
  title: Bring your work together
  subtitle: A clearer view of the work that matters.
  duration: 5
closing:
  title: See the difference
  subtitle: Keep your team aligned.
  duration: 5
workflow:
  - action: click
    selector: '[data-testid="new-task"]'
    chapter: PLAN THE WORK
    caption: Capture deliverables in one shared plan.
    pause: 5
    zoom: 1.15
    keyframe: true
    assertions:
      - kind: visible
        selector: '[role="dialog"]'
```

Actions include `navigate` (optional relative or absolute `url`), `click`, `type` (with `text`), `select` (native select option value in `text`), `scroll` (with `scroll_y` wheel delta), `hover`, and `wait` (with `pause` in seconds). Action selectors use Playwright syntax. The optional `chapter`, `caption`, `pause`, `zoom`, `highlight`, and `keyframe` properties control storytelling. Assertions include visible, hidden, text (contains), value (equals), and URL (equals).

The `visuals` block tunes presentation: `cursor`, `click_indicator`, `highlight`, `cursor_duration`, `transition`, `camera_margin` (context padding as a fraction of the smaller viewport side), `camera_min_ratio` (minimum framed area of the viewport) and `caption_max_lines`. Camera zoom is always clamped so the framed target stays visible, and captions are sized to fit the reserved band.

Semantic instrumentation is opt-in. The `capture` block accepts `semantics` (`none` by default, `labels`, or `text`) and `max_text` (default 120). `context_selector` (default `dialog:modal`) names the element that represents application context for framing, the effects overlay and captured descriptors. Per-step `observe` selectors record extra element descriptors before and after the step.

Privacy protections are defensive, not guarantees. Password values and hidden-element text are never captured. Values of fields classified as sensitive (credentials, tokens, sessions, one-time codes, payment data, email, phone) are dropped, and sensitive elements expose no text. URLs written to the event log have their query string, fragment and embedded credentials redacted, while scheme, host and path are preserved. Truncation does not make a secret safe, path segments can contain sensitive identifiers, and the classifier can miss a secret with innocuous naming. Leave semantics at `none` unless the demonstrated page contains no sensitive content.

Use feature benefit copy for captions. Allow enough reading time, and select the specific target for focused zoom. A branding mapping can also be referenced by a YAML filename relative to the workflow.

## Troubleshooting

- **FFmpeg is missing or lacks required capabilities:** `vouchreel doctor` reports the selected executable and any missing filters or encoders. Install a full FFmpeg build and add its `bin` folder to `PATH`, or install the optional fallback with `python -m pip install "imageio-ffmpeg>=0.5"` (or `-e ".[ffmpeg]"` from a source checkout). If `PATH` contains an unusable FFmpeg, `doctor` reports a failure rather than silently switching to another executable; fix `PATH` or set `VOUCHREEL_FFMPEG` to a capable `ffmpeg.exe`.
- **Browser fails to launch:** the example and default `doctor` check use `browser_channel: chrome`, which requires Google Chrome installed on Windows. For Playwright-managed Chromium, remove `browser_channel` from the project YAML and run `python -m playwright install chromium`. If `PLAYWRIGHT_BROWSERS_PATH` is set, use the same value for installs and `vouchreel` commands.
- **Playwright reports a missing recording component or module:** run `python -m playwright install ffmpeg` for Chrome-channel workflows, and reinstall the package if Playwright itself is missing.
- **Font warning:** install the configured font family, or set `branding.font_file` to a readable `.ttf` file; remove an invalid `font_file` to use the default Arial family on Windows. Warnings do not block rendering, but text may use fallback metrics or a substituted font.
- **Example destination already exists:** `vouchreel example` never overwrites existing files; pass a new `--destination`. Keep the exported files together because the example's URL and `branding.yaml` paths are relative to `workflow.yaml`.
- **PowerShell will not activate the environment:** run commands through `.\.venv\Scripts\python.exe -m vouchreel` instead.
- **Kokoro + sherpa narration is unavailable or incomplete:** run `vouchreel doctor --project <workflow.yaml>`. Install the optional dependency with `python -m pip install "vouchreel[tts-sherpa]"`, and verify the user-supplied model directory contains one ONNX model, `voices.bin`, `tokens.txt` and readable lexicon file(s). See the [Kokoro setup guide](docs/guides/KOKORO_SETUP.md).

## Tests

```powershell
python -m pytest
```

The browser tests use installed Chrome. See [architecture](docs/architecture.md) and [roadmap](docs/roadmap/IMPLEMENTATION_PLAN.md) for design and current status.

## License

Vouchreel Community Edition is released under the [MIT License](LICENSE).
