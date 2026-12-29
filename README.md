# Vouchreel

Vouchreel is an evidence-first workflow intelligence platform: it records real Chromium application interactions and turns a declarative walkthrough into a branded, caption-led MP4. All browser automation, storytelling and encoding run locally. No API keys are required.

## Install on Windows

Use Python 3.10 or newer. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[ffmpeg,test]"
$env:PLAYWRIGHT_BROWSERS_PATH = (Join-Path (Get-Location) '.venv\browsers')
python -m playwright install ffmpeg
vouchreel doctor --project examples/workflow.yaml
```

The example uses locally installed Chrome. For managed Chromium, run `python -m playwright install chromium` with the same environment variable and remove `browser_channel: chrome` from the workflow. A normal FFmpeg installation on PATH is also supported. Use a build containing libx264, libass and zoompan.

If script activation is disabled, run commands through `.\.venv\Scripts\python.exe -m vouchreel` instead. Keep the recording binary path set in the current shell.

## Generate the example

```powershell
vouchreel validate examples/workflow.yaml
vouchreel explore examples/workflow.yaml --output output/exploration.json
vouchreel verify examples/workflow.yaml --output output/verification
vouchreel render examples/workflow.yaml --output output/my-run
```

The sample application is a self-contained local HTML workspace with task creation, status changes, filtering and search. No server is needed. Open the generated `output/my-run/walkthrough.mp4` in a media player.

`vouchreel verify` runs the workflow in a browser without recording video, rendering or requiring FFmpeg, continues through later assertions and steps after a definitive assertion failure, and writes `verification-report.json` into an initially empty output directory (default `output/verification`); the default capture provider also writes `events.jsonl`. It stops safely on page/browser loss, failed actions or navigation errors and reports the remaining steps and assertions as `UNVERIFIED`. The report is deterministic for the same project and events; it includes sanitized project/URL identity and a SHA-256 project hash, step and assertion statuses, observations, evidence references, warnings and execution-stop metadata. The command exits `0` only for an overall `PASS`; `FAIL`, `UNVERIFIED`, `NOT_ASSERTED`, `OBSERVED` and setup errors exit nonzero. `render` keeps its existing fail-fast behavior and does not require verification.

### Explicit provider overrides

`render` and `verify` accept optional explicit import specifications for provider injection, using `module:attribute` or `module.attribute`. The target may be an existing provider instance, a no-argument provider class or a no-argument callable factory returning an instance:

```powershell
vouchreel render examples/workflow.yaml --output output/custom --capture-provider myproviders.capture:Provider --renderer myproviders.render:Renderer
vouchreel verify examples/workflow.yaml --output output/custom-verify --capture-provider myproviders.verify:Provider
vouchreel narrate examples/workflow.yaml --provider myproviders.narration:Provider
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

## Tests

```powershell
python -m pytest
```

The browser tests use installed Chrome. See [architecture](docs/architecture.md) and [implementation plan](docs/plans/PLAN.md) for design and current status.
