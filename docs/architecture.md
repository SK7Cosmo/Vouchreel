# Architecture

Vouchreel has four independent layers.

1. **Configuration**. Pydantic models validate the declarative project and workflow loaded from YAML. Relative project URLs, branding files and audio assets resolve against the configuration file. Visual options cover the cursor, click ripple, highlight, camera margin and minimum framing, camera easing (`cosine` by default or `linear`), transition duration and style (`fade` by default or `cut`), and the maximum caption lines. Each action may optionally override the camera transition duration for its scene. Optional audio options cover per-step narration (with a scene-relative offset of 0–30 seconds) and a background track with independent volumes; all audio fields default to no audio. Each step may instead carry a list of scene-relative caption cues (`CaptionCue`), which default to empty so existing `caption` behavior is unchanged. Actions may also carry scene-relative annotated callouts (`Annotation`), defaulting to empty.
2. **Browser execution**. Playwright owns browser/context lifetimes, navigation, actions, assertions and accessibility inspection. Structured events record successful and failed execution, action timestamps, the coordinates of targeted elements and, when the configured context layer is open, the union of the target and context bounds. The event clock is aligned with the first painted page, because the recorder timeline starts there. Capturing uses Playwright's continuous browser video recording. Schema-2 instrumentation adds a `capture_meta` marker and privacy-bounded element descriptors around each step (see *Capture instrumentation and privacy*).
3. **Visual effects**. The default DOM effects provider installs a shadow DOM overlay with a pointer, animated movement, temporary element highlights and click ripples. It does not replace application content. The overlay is pointer-transparent and follows the configured context layer when it is a native dialog. The renderer frames the target (or context) with a minimum size and margin, clamps zoom so the framed area stays in view, and eases zoom and focal-point keyframes. It draws chapter headings and explanatory captions with adaptive sizes in a reserved bottom band.
4. **Composition**. Pillow draws branded title and closing cards and measures them for overflow. FFmpeg decodes the recorded WebM, applies the camera, captions and fades, and encodes 1920×1080 H.264 at 30 FPS. The browser body is scaled 1:1 or down into a 900-pixel-high area above a 168-pixel caption band. A concatenation step joins the opening, body and closing. The output is decoded and checked for format.

```mermaid
flowchart LR
    YAML[Project YAML] --> Config[Validated project]
    Config --> Browser[Playwright executor]
    Browser --> Events[JSONL events]
    Browser --> Footage[Raw browser video]
    Browser --> Frames[Keyframes]
    Events --> Renderer[FFmpeg composition]
    Footage --> Renderer
    Config --> Renderer
    Renderer --> MP4[MP4 and SRT]
    Renderer --> Visual[Visual diagnostics]
    MP4 --> Validate[Decode validation]
```

## Extension interfaces

Vouchreel has five explicit extension seams in `vouchreel/interfaces.py`. They are plain Python protocols: duck-typed implementations are accepted without inheritance, and only `NarrationProvider` is decorated with `@runtime_checkable`. There is no plugin registry, entry-point discovery, environment scan or provider field in project YAML.

| Interface | Purpose | Required callable(s) | Default implementation | Explicit CLI selection |
|---|---|---|---|---|
| `CaptureProvider` | Capture the render footage and execution events | `capture(project, directory) -> CaptureResult` | `PlaywrightCapture()` | `render --capture-provider` |
| `VerificationCapture` | Capture verification events without rendering | `capture(project, directory) -> VerificationResult` | `PlaywrightCapture(verification=True)` for `verify` | `verify --capture-provider` |
| `Renderer` | Compose the final artifact and diagnostics | `render(project, capture, directory) -> Path` | `FFmpegRenderer()` | `render --renderer` |
| `NarrationProvider` | Optionally synthesize narration audio for a project | `synthesize(text, directory) -> Path` | none bundled | `narrate --provider` |
| `BrowserEffects` | Draw pointer, highlight and click feedback in the page | `install(context, project)`, `move(page, x, y)`, `highlight(page, box)`, `click(page)` | `DOMEffects()` | no dedicated flag; inject through a capture provider |

### CaptureProvider

`capture(project, directory)` receives the validated `Project` and the empty output directory, and returns a `CaptureResult(footage, events, duration)` where `footage` is a `Path`, `events` is the structured event list and `duration` is elapsed seconds. The default `PlaywrightCapture()` writes the raw browser recording, `events.jsonl` and requested keyframes into the output directory, plus a best-effort `failure.png` screenshot when capture fails. `render_project` passes the returned result to the renderer and counts its `step_passed` and `assertion_passed` events.

A custom capture provider owns whatever capture artifacts it returns or requires. If `events.jsonl` is part of the expected evidence set, the capture provider must write it; `render_project` does not synthesize the event log. Inject a custom provider with `render_project(..., capture_provider=...)` or select it with `render --capture-provider module:attribute`.

### Renderer contract

A custom renderer must satisfy the current `render_project` orchestration contract:

1. Implement `render(project, capture, directory)`, receiving the validated project, the `CaptureResult` and the output directory.
2. Return the rendered artifact as a `Path`.
3. Create `visual-report.json` in the output directory. It must be a JSON object containing at least a `summary` mapping, plus `warnings` and `notes`. `render_project` merges the keys of `summary` with `warnings`, `notes` and `"report": "visual-report.json"` into the evidence returned to the caller. A missing file, unreadable JSON, malformed JSON or missing required key raises an error, causing `render_project` and the CLI to fail after capture/render.
4. Return an artifact compatible with the current FFmpeg-based `validate_output()` behavior. `render_project` always calls `validate_output(path)`, which runs FFmpeg decode validation on the returned file: it must be a decodable MP4 at 1920×1080 and 30 FPS, and any audio stream must be decodable AAC. There is no validator injection seam; `validate_output` supplies `path`, `duration_seconds`, `resolution`, `fps`, `decode`, `bytes` and optional audio evidence.

The default `FFmpegRenderer` satisfies this contract and writes `walkthrough.mp4`, subtitles, cards, encoder logs and `visual-report.json`. Its `visual-report.json` includes the required `summary`, `warnings` and `notes` fields.

### VerificationCapture contract

`capture(project, directory)` executes the workflow without rendering and returns a `VerificationResult`-compatible object. Canonically this is `VerificationResult(events, stopped=False, duration=0.0)`. `verify_project` consumes `result.events` and passes them to `build_verification_report`; the canonical dataclass also carries `stopped` and `duration` metadata, while report execution-stop metadata is derived from the event stream itself (a terminal `step_failed` without `capture_complete`). The event data consumed by report generation includes `capture_meta` (optional), assertion events (`assertion_passed`, `assertion_failed`, `assertion_error`, `assertion_not_evaluated`, including their additive `observed` payloads), `outcome_captured`, `outcome_concluded`, `step_started`, `step_passed`, `step_failed` and `capture_complete`; the pure builder also accepts JSONL-shaped records, as detailed under *Verification report* and *Verification execution*.

Output ownership is split explicitly:

- `verify_project` creates the initially empty output directory, invokes the capture provider, builds the report from the returned events and writes `verification-report.json`. It never writes `events.jsonl`.
- The default `PlaywrightCapture(verification=True)` writes `<directory>/events.jsonl` through `EventLog` during capture, and does not record video, render, take screenshots/keyframes or require FFmpeg.
- A custom `VerificationCapture` owns writing `events.jsonl` when that evidence artifact is required. `verify_project` neither creates it automatically nor overwrites a file the provider wrote.

Inject a custom verification provider with `verify_project(..., capture_provider=...)` or select it with `verify --capture-provider module:attribute`.

### NarrationProvider contract

`NarrationProvider` is the opt-in synthesis seam (`synthesize(text, directory) -> Path`). Implementations receive narration text and a destination directory, write an audio file inside that directory and return its `Path`; failures must raise a clear error. No concrete provider is bundled, and rendering never depends on one. Python callers inject an instance into `narrate_project`; CLI users select one with `narrate --provider` or through the shared resolver. A minimal custom implementation:

```python
from pathlib import Path


class MyNarrationProvider:
    def synthesize(self, text: str, directory: Path) -> Path:
        output = directory / "voice.wav"
        # Synthesize audio for ``text`` and write it to ``output``.
        return output
```

The full orchestration behavior (which actions are selected, destination layout, YAML updates and failure handling) is documented under *Recorder-generated projects and optional narration synthesis*.

### BrowserEffects contract

`BrowserEffects` controls the in-browser visual feedback used by render capture. `install(context, project)` attaches the effect layer to a Playwright context; `move(page, x, y)` positions the pointer, `highlight(page, box)` highlights a target rectangle and `click(page)` triggers click feedback. The default `DOMEffects` installs a shadow-DOM overlay with pointer, highlight and click ripple. Effects are installed only during render capture and are skipped by verification.

Inject custom effects through a capture provider: `PlaywrightCapture(effects=MyEffects())`. There is no dedicated CLI `--effects` option; a configured capture provider can still be supplied explicitly via `render --capture-provider` if custom effects are needed from the CLI.

```python
from pathlib import Path
from vouchreel.browser import PlaywrightCapture
from vouchreel.cli import render_project


class MyEffects:
    def install(self, context, project) -> None:
        ...  # attach page scripts/overlays

    def move(self, page, x: float, y: float) -> None:
        ...

    def highlight(self, page, box: dict) -> None:
        ...

    def click(self, page) -> None:
        ...


render_project(
    Path("examples/workflow.yaml"),
    Path("output/my-run"),
    capture_provider=PlaywrightCapture(effects=MyEffects()),
)
```

### Explicit provider resolution and CLI selection

Providers are always selected explicitly. Python callers may pass already-constructed objects to `render_project`, `verify_project`, `PlaywrightCapture` and `narrate_project`. CLI commands accept explicit import specifications: `render` takes `--capture-provider` and `--renderer`, `verify` takes `--capture-provider`, and `narrate` takes `--provider`. Specifications use `module:attribute` or `module.attribute` and resolve to an existing provider instance, a no-argument provider class (instantiated by Vouchreel) or a no-argument callable factory returning a provider instance. A bare module specification may resolve a module-level `provider` attribute when the module itself does not satisfy the contract. The shared resolver in `vouchreel/providers.py` validates required callable methods: `capture(project, directory) -> CaptureResult` for `CaptureProvider`, `capture(project, directory) -> VerificationResult` for `VerificationCapture`, `render(project, capture, directory) -> Path` for `Renderer`, and `synthesize(text, directory) -> Path` for `NarrationProvider`. Missing modules or attributes, invalid specifications, constructor/factory failures and non-conforming providers fail with deterministic errors. `render` and `verify` resolve their explicit specifications before creating output artifacts so an invalid specification leaves no partial output directory.

Explicit provider specifications execute trusted Python code with the caller's privileges: importing a module runs its top-level code and resolving a class or factory calls it. There is no sandbox, and specifications should only come from trusted operator input. There is no plugin discovery, entry-point registry, environment variable lookup or configuration-based provider selection; provider choice is never stored in project YAML. When CLI options are omitted, the existing defaults are used: `PlaywrightCapture()` and `FFmpegRenderer()` for `render`, and `PlaywrightCapture(verification=True)` for `verify`.

## Reusable orchestration

`vouchreel.cli.render_project(project, output, capture_provider=None, renderer=None)` is the public Python entry point for executing the capture -> render -> validate pipeline. It accepts a project as a YAML ``Path`` or an already-loaded ``Project`` object, and optional injected capture and renderer implementations that conform to the ``CaptureProvider`` and ``Renderer`` protocols. When no providers are supplied, the existing ``PlaywrightCapture`` and ``FFmpegRenderer`` implementations are used as defaults. The CLI ``render`` command is a thin adapter over ``render_project``.

Example::

    from pathlib import Path
    from vouchreel.cli import render_project

    evidence = render_project(
        Path("examples/workflow.yaml"),
        Path("output/my-run"),
    )
    # evidence contains path, duration_seconds, resolution, fps, decode,
    # steps_passed, assertions_passed and visual diagnostics.

Custom implementations::

    import json
    from pathlib import Path

    class MyCapture:
        def capture(self, project, directory) -> CaptureResult:
            ...

    class MyRenderer:
        def render(self, project, capture, directory) -> Path:
            artifact = directory / "walkthrough.mp4"
            ...  # render a validated 1920x1080, 30 FPS MP4 artifact
            (directory / "visual-report.json").write_text(
                json.dumps({"summary": {}, "warnings": [], "notes": []}),
                encoding="utf-8",
            )
            return artifact

    evidence = render_project(
        Path("examples/workflow.yaml"),
        Path("output/my-run"),
        capture_provider=MyCapture(),
        renderer=MyRenderer(),
    )

`vouchreel.cli.verify_project(project, output, capture_provider=None, *, source=None)` is the equivalent public entry point for standalone verification without rendering; see *Verification execution* below. Custom verification capture systems inject a `VerificationCapture` implementation directly, for example `verify_project(Path("examples/workflow.yaml"), Path("output/verification"), capture_provider=MyVerificationCapture())`; `verify_project` consumes its returned events, writes `verification-report.json`, and leaves `events.jsonl` ownership to the provider. Coding agents and future MCP adapters can consume the exploration JSON, execution JSONL and verification report through stable field names. Workflows can be authored from text-only inspection and explicit selectors. The initial CLI is a thin adapter around the Python API.

## Capture instrumentation and privacy

The JSONL envelope is unchanged: `{"kind", "time", "step", "data"}`. Schema 2 is additive. After the event clock is aligned, `capture_meta` records `schema: 2`, the tool and version, the viewport and the configured `context_selector`. Consumers treat a missing `capture_meta` as schema 1. No existing event or field is renamed or removed.

A descriptor is a plain dictionary with exactly these keys:

```json
{
  "selector": "#total", "count": 1, "present": true, "visible": true,
  "box": {"x": 1180.0, "y": 132.0, "width": 24.0, "height": 22.0},
  "tag": "b", "role": null, "label": "Total deliverables", "text": "6", "value": null
}
```

- `box` uses Playwright bounding-box coordinates in viewport CSS pixels, rounded to two decimals. It is `null` when the element is absent or invisible.
- `count` is the number of matches; geometry and semantics come from the first match.
- `tag`, `role`, `label`, `text` and `value` are `null` unless `capture.semantics` enables them. `labels` captures tag, role, label and non-secret form values; `text` additionally captures visible text. Semantics are `none` by default.
- `text` and `label` are whitespace-collapsed and truncated to `capture.max_text` (default 120, maximum 1000).
- `value` is captured only for `input`, `select` and `textarea` whose field is not classified as sensitive. Hidden elements expose no label, text or value, and sensitive elements expose no text either. Text of unrelated page content is never read: only selectors referenced by the workflow (target, assertions, `observe`, context) are inspected.

Sensitive-field classification is a conservative heuristic over the input type, `name`, `id`, `autocomplete`, accessible label and placeholder. It treats the following as sensitive: password/credential fields; email and telephone input types; password, one-time-code and payment autocomplete hints; and words or word pairs such as token, api key, access token, secret, session id, otp, one-time/verification/security code, card number, cvv, ssn, iban, phone number and email address. It is deliberately not based on autocomplete alone. Ordinary application fields (title, search, owner, notes, author) keep their values. The classifier is defensive, not a guarantee: it can have false positives (an ordinary field named `token-count`) and false negatives (a secret held in a field with innocuous naming, or a secret embedded in a wrapper's visible prose).

URLs written to the event log are sanitized consistently: `navigation`, `step_passed`, the before/after URLs in `outcome_captured`, URL-kind assertion expectations in both `assertion_passed` and `outcome_captured`, URL observations, and URL tokens inside failure error text. Query strings and fragments are replaced with `<redacted>`, user-info credentials are removed, and scheme, host and path are preserved. Relative, `file://` and malformed URLs are handled; opaque payload schemes (`data:`, `javascript:`, `mailto:`, `tel:`, `sms:`) keep only their scheme. Path segments are still shown because they are useful, and they can themselves contain sensitive identifiers (user IDs, emails, object names); a URL with no query is not automatically safe.

Instrumentation points: a pre-action snapshot of the target, assertion selectors, `observe` selectors, context and URL; an assertion event target descriptor and additive `observed` structure immediately after each assertion is evaluated; and a post-assertion snapshot emitted as `outcome_captured` with before/after descriptors for the same selectors plus URL state. Descriptor gathering is time-bounded (500 ms per operation) and best effort: detached elements, invalid selectors and timeouts degrade to an absent descriptor instead of failing the step.

Assertion events (`assertion_passed`, `assertion_failed`, `assertion_error` and `assertion_not_evaluated`) carry an additive `observed` object: `field` (`visible` for visible/hidden assertions, otherwise the assertion kind), `available`, `value`, `target_present`, `source` (`assertion_target` or `assertion_url`), and `unavailable_reason`. Observations reuse the existing privacy policy: visibility and sanitized URL observations are always available for evaluated assertions; text requires `capture.semantics: text`; values require semantic capture enabled; hidden or sensitive fields expose no value; text and values are collapsed and clipped to `capture.max_text`. When no observation can be recorded, `available` is `false`, `value` is `null`, and the closed reason is `capture_semantics_disabled`, `sensitive_field`, `target_unavailable`, `observation_error`, `observation_unavailable` or `not_evaluated`. Assertion statuses and fail-fast behavior are unchanged; the existing `target` descriptor and all prior event keys remain present.

Privacy limits are deliberate and documented honestly: no page HTML, DOM tree, cookies, storage or network data is collected; truncation bounds exposure but is not anonymisation, and a truncated secret is still a leak; URL sanitization removes query, fragment and credentials but not sensitive path content; free-form browser error text is best-effort URL-scrubbed, not otherwise rewritten; captions, selectors and application labels are authored or application content; and enabling `text` or `labels` on a page with sensitive material that the heuristic does not recognise remains the author's responsibility. The event log is written to disk by design.

## Outcome domain

`vouchreel/outcomes.py` is the browser-independent outcome domain. It works on JSON-native dictionaries produced by the capture layer and defines closed vocabularies: outcome statuses `verified`, `failed`, `inconclusive`, `observed`; assertion statuses `passed`, `failed`, `error`, `not_evaluated`; and two reason vocabularies. Outcome reasons are `no_assertions`, `all_assertions_passed`, `assertion_failed`, `assertion_error`, `target_missing`, `page_unavailable`, `capture_aborted`. Assertion reasons are `expectation_met`, `expectation_not_met`, `invalid_selector`, `page_unavailable`, `target_detached`, `descriptor_unavailable`, `capture_aborted`. The two stay distinct except for `page_unavailable` and `capture_aborted`, which apply at both levels. Assertion IDs are deterministic and unique within a capture: `step-{step}-a{position}`.

Outcome derivation follows this truth table:

| Condition | Outcome |
|---|---|
| No assertions, step completed | `observed` |
| All evaluated assertions passed | `verified` |
| At least one assertion failed | `failed` |
| No definitive failure, at least one evaluation error | `inconclusive` |
| Capture aborted before evaluation | `inconclusive` |

A definitive failure takes precedence over evaluation errors, and an abort is only decisive when nothing failed. Assertions that were not evaluated can never produce `verified`. An assertion timeout is classified as `failed` by the browser integration when it is evaluated.

A conclusion records the step, status, reason, assertion summaries, `verified_claims` (only passed assertions, referenced by ID), `unverified_changes`, `contradictions`, `warnings` and `stability`. `changed_fields(before, after)` compares two descriptors field by field in canonical order and reports only changes: a change never implies success or failure. A descriptor change is unverified unless a passed assertion with the same selector can vouch for that field. Stability is `stable`, `unstable` or `unknown`; one-sided observations stay unknown rather than being inferred.

Replay is plain serialization: `read_events(path)` reconstructs `Event` objects from a UTF-8 JSONL log with ordering and payloads preserved, raising a clear error for malformed records, and `outcomes_from(events)` extracts `outcome_concluded` payloads in order, ignoring unrelated and unknown kinds so historical logs without conclusions replay as an empty list.

Privacy stays layered: the capture layer owns sanitization of URLs, descriptors and assertion expectations. The outcome domain never reads page content, carries no expectation of its own, and never persists raw exception text; it only references already-sanitized assertion records by ID.

## Verification report

`vouchreel/verification.py` is a pure reporting layer separate from browser execution, rendering, audio, camera and annotation modules. Importing it does not load Playwright or FFmpeg. `build_verification_report(project, events, source=None)` accepts the existing `Event` objects or raw JSONL-shaped records and returns a deterministic JSON-native report without mutating its inputs. `write_verification_report(report, path)` writes indented UTF-8 JSON, creates parent directories and returns the written `Path`.

The report has `schema: 1`, `project` (`source`, sanitized `url` and a SHA-256 of the canonical JSON project snapshot), `events` (count, `capture_complete` and a copy of `capture_meta` when present), `execution`, `summary`, `steps` and `warnings`. Each planned workflow step is present even when it never ran. Steps record their index, action, report status, report reason, raw `outcome_concluded` status/reason and an evidence object with contradictions, unverified changes, stability, sanitized URL state, keyframe path when already recorded, and event references (`event_index`, `kind`, `time`, `step`, `role`). Assertions use the existing deterministic `step-{step}-a{position}` IDs and record kind, selector, sanitized expected value, report status/reason, raw status/reason, duration when recorded, actual observation when already captured, and evidence availability with event references.

`execution` is additive stop metadata: `{"stopped": false, "step": null, "error": null}` for a completed workflow, or `{"stopped": true, "step": <step or null>, "error": {"category": ..., "reason": ...}}` when the event log ends with a `step_failed` event and has no `capture_complete`. Only the closed `step_failed` error codes are copied, never exception text; an `execution stopped` warning is also added. This distinguishes a completed workflow with failed assertions (not stopped) from execution that was cut short; steps and assertions after the stop remain `UNVERIFIED` rather than being fabricated.

Report statuses extend the raw outcome vocabulary rather than changing it:

| Report status | Meaning |
|---|---|
| `PASS` | All configured assertions passed and no contradiction exists. |
| `FAIL` | A definitive assertion failure or a recorded/derived contradiction exists. |
| `UNVERIFIED` | An evaluation error, not-evaluated assertion, unreached step or missing evidence prevents verification. |
| `OBSERVED` | A completed step had no assertions. |
| `NOT_ASSERTED` | The workflow has no assertions at all and never receives `PASS`. |

Workflow precedence is `FAIL > UNVERIFIED > PASS > OBSERVED`, with zero-assertion workflows reported as `NOT_ASSERTED` when no unverified or failed step applies. Contradictions override a raw `verified` outcome at report level while the recorded `outcome_concluded` payload stays unchanged. Assertion events' explicit `observed` payload is authoritative when present and is validated strictly against the documented observation fields, value types and closed reason vocabulary; malformed explicit payloads never fall back to legacy evidence, report `actual: null` with `unavailable_reason: "observation_error"`, and turn a raw passed assertion into `UNVERIFIED` rather than `PASS`. Logs without `observed` remain supported through the original descriptor/outcome-capture fallback. Valid unavailable observations never produce `FAIL`: text/value assertions report `actual: null` and an unavailable reason (`capture_semantics_disabled`, `sensitive_field`, `target_unavailable`, `observation_error`, `observation_unavailable`, `not_evaluated` or `evidence_missing`) while preserving the recorded assertion status. Unreached planned assertions are reported `UNVERIFIED`; no execution events or outcomes are fabricated. Raw reasons are preserved alongside report-level explanations.

## Verification execution

`vouchreel.cli.verify_project(project, output, capture_provider=None, *, source=None)` runs standalone workflow verification and writes `verification-report.json` into an initially empty output directory (by default `PlaywrightCapture(verification=True)`). It accepts a project YAML `Path` or an already-loaded `Project` and an optional injected `VerificationCapture` stub. `verify_project` writes only `verification-report.json`; the default provider writes `events.jsonl` alongside it, while an injected provider owns that file if required. It never constructs a renderer, invokes FFmpeg, records video, takes screenshots or captures keyframes, and does not require any visual, audio, camera or annotation configuration to execute. The pure report builder and writer in `vouchreel/verification.py` remain independent of these layers.

Verification reuses the existing browser action dispatch, targets, `evaluate_assertion`/`check_assertion` semantics and event vocabulary. It runs as a browser context without video recording, effects overlay installation, pointer animations, step pauses or keyframe screenshots. Assertion events keep their existing payload shape and include the additive `observed` object described above.

- **Continue after definitive failures:** a failed assertion, or an assertion evaluation error such as a detached target or invalid selector, is recorded with its existing status and reason. Remaining assertions in the step and later workflow steps are still evaluated as long as the browser page is usable.
- **Stop safely on execution errors:** browser/session/page loss, a failed action or unsafe navigation stops verification. A started step receives the existing terminal outcome (for example `inconclusive` with `page_unavailable`, `target_missing` or `capture_aborted`); a bounded `step_failed` event is the final record. Assertions in a started step that could not be evaluated are recorded `not_evaluated` using existing events; steps that never ran stay unobserved in the report as `UNVERIFIED` (`step_not_run`), and no outcomes, assertion events or observations are invented for them. The default provider leaves `events.jsonl` in the output directory for inspection; custom providers are responsible for writing that log when needed.
- **Completed workflows:** when every step executes, even with failed assertions, verification emits `capture_complete`. A failed step still emits `step_failed` after its conclusion, but the report shows `execution.stopped: false`.
- **Setup failures:** an invalid project, a non-empty output directory, or a browser launch/context failure before verification begins raises an error before any report is written. An initial page navigation failure after the browser session exists is recorded as a stopped execution with `step: null`.

The CLI command `vouchreel verify project.yaml [--output output/verification] [--capture-provider module:attribute]` loads and validates the project first, resolves any explicit verification capture provider before creating output artifacts, calls `verify_project`, prints the report JSON and writes `verification-report.json`. It exits `0` only when the overall report status is `PASS`; `FAIL`, `UNVERIFIED`, `NOT_ASSERTED`, `OBSERVED` or any setup error exit nonzero. `render` and `PlaywrightCapture().capture` keep their existing fail-fast assertion behavior and rendering pipeline unchanged; `render` does not require or produce a verification report.

## Camera model

Each scene contributes a camera shot. A shot's focal frame is the target box, unioned with the configured application context (default `dialog:modal`), expanded to a minimum fraction of the viewport, padded by a configurable margin and shifted inside the viewport. The effective zoom is the smallest of the authored zoom, the zoom at which that frame exactly fills the view, and the authored limit. Zoom and focal point become time-keyframed segments interpolated with an ease. A flat segment holds the current zoom between adjacent scenes, so back-to-back shots do not dip to full frame. After the last scene the zoom eases back to 1 while the body fades out.

### Camera easing and transitions

Camera movement is independent from visual fades. `visuals.easing` selects the interpolation used by the `zoompan` expressions, `visuals.transition` is the default ramp duration, and `visuals.transition_style` controls only the opening/body/closing visual fades:

- **Easing** supports `cosine` (the default, preserving existing expressions byte-for-byte) and `linear` (direct interpolation over the transition interval). Focal-point clamping and zoom bounds are unchanged. No other easing types are supported in this milestone.
- **Per-action transition duration** is optionally set with `Action.transition` (0.1–2 seconds). It overrides `visuals.transition` for that action's camera ramp, including the final return to full frame when it belongs to the last scene. When omitted, the global duration applies. Ramps stay bounded to the scene duration so adjacent keyframes remain monotonic and valid.
- **Visual transition style** is `fade` by default (existing card fades and body fade in/out) or `cut`. `cut` removes only the card and body fade filters, preserves card durations, keeps the camera `zoompan` movement and its configured easing active, and still concatenates opening, body and closing in order. `cut` does not disable camera movement.

```yaml
visuals:
  transition: 0.5          # default camera ramp duration
  transition_style: fade   # "fade" (default) or "cut"
  easing: cosine           # "cosine" (default) or "linear"
workflow:
  - action: click
    selector: "#save"
    zoom: 1.3
    transition: 0.8        # optional per-action camera ramp override (0.1–2s)
```

Deferred capabilities: cross-dissolves or wipes between scenes, and intra-scene multi-target camera movements (which require a timed multi-keyframe event model).

## Caption model

Captions are rendered in ASS with bottom alignment inside the reserved band. Each caption is wrapped explicitly and the largest font size that fits the configured line count and band height is selected. Chapter text is placed above the caption using the measured caption block height, so wrapping cannot push text off screen. The SRT mirrors the same scenes with the opening-card offset. Long captions that do not fit at the minimum size are still rendered but reported.

A step may define multiple independently timed caption cues through `CaptionCue(text, start, end)`. Start and end are seconds relative to the beginning of the step's scene; `start` must be non-negative, `end` must be greater than `start`, and text must not be empty. The capture recorder includes the cues in the `story_start` event, `scenes_from()` preserves them on the `Scene`, and `export_subtitles()` converts them to absolute body-relative timestamps (`scene.start + cue.start`, clamped to the scene's rendered end). Cues that begin at or after the scene end, or that lie outside the available video duration, are dropped; malformed entries are ignored. Cues are sorted chronologically and deterministically within a scene.

ASS dialogue stays body-relative, while SRT entries add the opening-card duration so they align with the full video. Each cue gets the same adaptive wrapping and sizing as a legacy caption, and chapters still cover the whole scene. When `cues` is present and non-empty, the cues replace `Action.caption` for that step, including SRT output; when `cues` is absent or empty, the existing scene-level caption path is used unchanged (byte-identical ASS and SRT for existing projects).

```yaml
workflow:
  - action: click
    selector: "#save"
    chapter: CREATE A DELIVERABLE
    caption: Save the deliverable.
    cues:
      - text: Click Save to store the draft.
        start: 0.0
        end: 1.5
      - text: The saved badge confirms it worked.
        start: 1.8
        end: 3.2
```

Known limitation: caption cues are authored (or supplied by an external process) and carry no automatic transcription, speech recognition or forced alignment; cue timing relative to narration is the author's responsibility.

## Annotation model

`Action.annotations` holds optional element-anchored callouts. Each `Annotation` has non-empty `text`, a `placement` of `above` (default), `below`, `left` or `right`, a non-negative scene-relative `start` (default `0`), an optional `end` that must exceed `start`, and a finite `offset` (additional separation in output pixels, default `0`). When `end` is omitted, the annotation lasts until the associated scene ends. Times are relative to the beginning of the scene and are clamped to the rendered scene interval; annotations starting at or after the scene end are not emitted. Existing projects without annotations validate unchanged, and ASS/SRT/diagnostic output is byte-identical to the previous behavior.

`vouchreel/annotations.py` performs pure timing and coordinate mapping. A browser element box is mapped through the same camera crop used by `zoompan`: the scene's camera state `(zoom, focal point)` is evaluated from the existing keyframes at the annotation time, the viewport crop is computed with the existing crop bounds, and the crop is mapped into the composed 1920×1080 frame including body scaling, horizontal padding and top offset. Placement is computed around the mapped target box, then clamped to the safe body region above the caption band so labels stay inside the frame and avoid captions where practical. During a camera move the label position is sampled per output frame and emitted as contiguous ASS `\pos` events, so it follows its element through zoom and pan rather than sitting at raw browser coordinates.

ASS receives an `Annotation` style and overlay dialogue events alongside captions when annotations are present. Annotations are never written to `walkthrough.srt`, caption behavior is unchanged, and audio planning/mixing is untouched. If an annotation's target has no usable bounding box, it uses a safe fallback position at the top-left of the body and records a missing-geometry diagnostic. `visual-report.json` adds an `annotations` list only when annotations are configured, recording text, placement, planned body-relative interval, computed position and size, missing-target/clamped/overflow flags and warnings; those warnings also join the report warning list. With no annotations the existing report fields and values are unchanged.

```yaml
workflow:
  - action: click
    selector: "#save"
    caption: Save the deliverable.
    annotations:
      - text: Saves your draft
        placement: right
        start: 0.4
        end: 2.0
        offset: 8
      - text: Confirmation appears here
        placement: below
        start: 1.0
```

Known limitations: labels are plain text without leader lines, arrows or icon markers; placement is clamped rather than collision-solved against other annotations or chapters; target geometry comes from the captured scene box (no per-scene re-querying during rendering); and the keyframe camera model only supports one settled target per scene, so annotations cannot track multiple intra-scene camera targets. Crossfades/wipes and intra-scene camera sequences remain deferred.

## Audio planning and composition

`vouchreel/audio.py` is a pure planning and filter-building module with no subprocess or capture dependency. `plan_audio(project, scenes, opening_duration, durations)` pairs `Action.narration` with rendered scenes in workflow order and returns an `AudioPlan` of ordered `AudioCue(kind, path, start, volume)` entries plus advisory warnings. Scene timestamps stay body-relative; only the plan applies the opening-card offset, placing narration at `opening.duration + scene.start + narration_offset`. Background audio starts at the full-video origin (`0.0`). Clip durations are injected by the caller, so the planner can flag narration longer than its scene or extending past the end of the body without touching media files. Missing audio assets produce warnings and their cues are skipped; if no usable cues remain the render still takes the silent path. Narration overflow (offset outside the scene window, clip longer than its scene, or clip extending past the end of the narrative body or total video) produces both warnings and blocking `AudioPlan.errors`, and rendering fails before encoding. Cues are sorted deterministically by start time, kind and path.

Composition keeps the existing silent video path intact. Opening, body and closing are still rendered and concatenated with stream copy exactly as before. When the plan has cues, one additional FFmpeg invocation muxes a mixed audio track into the finished silent `walkthrough.mp4`: the existing video is copied without re-encoding (`-c:v copy`), audio is encoded as 48 kHz stereo AAC at 192 kbps, and the result replaces the file atomically through a temporary file in the output directory. Projects without usable audio cues (no configuration, or only missing files) take the original path with `-an`, no extra FFmpeg invocations and unchanged output.

The filter graph resamples every input to 48 kHz stereo, trims it to the full-video duration, applies its configured volume and delays narrations with `adelay` to their planned absolute start. Background inputs are opened with `-stream_loop -1` and trimmed to the composed video duration, so a short track repeats instead of leaving silence at the end of the opening, body or closing, and a long track is cut at the end. Since background timing is absolute, it spans the opening card, body and closing card naturally. All cues are mixed with `amix` using `normalize=0` so configured volumes are respected, then passed through a limiter (`limit=0.95`) to avoid clipping when narration clips overlap or background is layered; the mix is padded and trimmed to the exact video duration measured from the concatenated file. `visual-report.json` records the planned cues and warnings under `audio`, and `validate_output` decodes an optional audio stream, requires AAC and reports `audio: {codec, decode}` when present while keeping silent output dictionaries unchanged.

Known limitations: narration files are user-supplied (the recorder does not capture audio yet); there is no automatic ducking, fade-in/out or crossfade for background or narration clips, and no word-level caption alignment. Short background tracks loop without crossfading. Timing inherits the existing 1–3 frame event/footage offset.

## Recorder-generated projects and optional narration synthesis

`CandidateStep` carries optional presentation metadata and user-authored assertions alongside its recorded action fields: `caption`, `chapter`, `cues`, `annotations`, `narration`, `narration_offset` and `assertions`. `aggregate_events()` copies these keys from a recording event only when the source event already contains them; ordinary recorder observations contain none of them, so defaults (including empty `assertions`) remain unchanged and no assertions are generated from recorded interactions or observed browser data. Review code can set these metadata values or assertions on a candidate before conversion. `CandidateStep.to_dict()` serializes assertions and nested metadata as JSON/YAML-friendly plain values, preserving assertion order and fields. `to_action()` and `candidate_workflow_to_project()` pass the supplied metadata and assertions into the validated `Action`, so they survive project generation and YAML round-trips (`save_project()`/`load_project()`), without changing confidence classification, review status or generated-YAML defaults. Invalid supplied metadata or assertions are rejected by normal `Action`/`Assertion` validation during conversion, with candidate-step context in `candidate_workflow_to_project()` errors.

`NarrationProvider` in `vouchreel/interfaces.py` is the opt-in provider protocol (`synthesize(text, directory) -> Path`). `vouchreel/narration.py` contains the injectable orchestration `narrate_project(project_path, provider, ...)`: it selects workflow actions that have narration text (timed cues in chronological order, otherwise `Action.caption`) and no existing narration audio path, invokes the explicitly supplied provider for each, and writes the returned audio file under `<project-dir>/narration/step-NN/`. It then updates only those actions' `narration` entries in the project YAML with project-relative paths, leaving existing narration paths and unrelated configuration values untouched. All synthesis completes before the YAML is rewritten; a missing provider, a provider exception or a missing output file fails with a clear error and leaves the YAML unchanged.

The opt-in CLI command `vouchreel narrate project.yaml --provider module:attribute` resolves an explicitly supplied provider through the shared explicit resolver (an instance, no-argument class or no-argument callable factory, with `module.attribute` and bare-module `provider` fallback accepted) and runs the same orchestration; without `--provider` it exits with a clear error. No provider is bundled for the explicit `provider` engine, and `render`, `generate`, `record`, `inspect` and normal projects with prerecorded narration never load or invoke a narration engine. Rendering has no TTS or provider dependency and audio mixing is unchanged.

Assisted narration approvals may instead select a built-in local engine. `sapi` is the default on Windows and uses installed SAPI5 voices through the optional `pyttsx3` extra. `sherpa` is an optional local neural engine using `sherpa-onnx` and user-managed Kokoro model files, exposed by the `vouchreel[tts-sherpa]` extra; it requires an explicit model directory, numeric speaker ID and lexicon file(s), never downloads models, and never falls back to SAPI5 or a third-party provider. `vouchreel narration approve` records the chosen engine and settings in the hash-bound approval, and `vouchreel narration synthesize` dispatches approved segments through the existing `NarrationProvider` contract. Engine-aware `vouchreel doctor` checks dependency availability and local model files without importing or loading `sherpa-onnx`. See [Kokoro + sherpa-onnx setup](guides/KOKORO_SETUP.md).

CLI provider examples:

```powershell
vouchreel render project.yaml --output output/demo --capture-provider myproviders.capture:Provider --renderer myproviders.render:Renderer
vouchreel verify project.yaml --output output/verification --capture-provider myproviders.verify:Provider
vouchreel narrate project.yaml --provider myproviders.narration:Provider
```

Each specification runs trusted code. Invalid specifications fail before output directories are created.

```yaml
workflow:
  - action: click
    selector: "#save"
    caption: Save the deliverable.
    cues:
      - text: Click Save to store the draft.
        start: 0.0
        end: 1.5
    narration: narration/step-01/voice.wav   # optional; generated or prerecorded
    narration_offset: 0.0
    annotations:
      - text: Saves your draft
        placement: right
```

Deferred and out of scope: cloud TTS services, SDKs, network or API-key/credential management, automatic narration during rendering, SSML controls, word-level caption alignment and audio capture in the browser recorder. Built-in local engines are limited to SAPI5 and optional user-configured Kokoro/sherpa-onnx; model assets are never bundled or downloaded. Generated YAML remains compatible with existing consumers; older Vouchreel versions still reject the newer optional fields under strict schema validation.

## Timing and failure semantics

The event clock begins when the browser context is created and is re-based immediately after the first navigation, matching the recorder's first painted frame. Story intervals cover pointer movement, interaction, assertions and reading pause. Short gaps between scenes are covered by holding the previous caption and camera shot. The body ends after the final reading pause plus the fade, so recorder padding is never shown. Video recording is finalized when the context closes. Errors emit a `step_failed` event with the step and error and attempt a diagnostic screenshot. Failed execution does not proceed into video composition.

## Diagnostics

`visual-report.json` records the body composition, caption band, per-scene camera frame and crop, whether the target and frame are visible, caption size and line count, card text sizes, idle seconds, caption-hold seconds and reading-pace warnings. When annotations are configured it also records each annotation's timing, placement, mapped position and geometry warnings. The CLI copies the summary, warnings and notes into `report.json`. Diagnostics are advisory and do not fail a render.

Current scope includes a single browser page, top-level document interactions, and silent videos. Browser-native scroll, selectors and assertions are supported. See the [roadmap](roadmap/IMPLEMENTATION_PLAN.md) for remaining enhancements.
