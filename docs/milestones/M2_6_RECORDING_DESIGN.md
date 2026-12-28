# M2.6.1 — Structured Workflow Recording Design

**Repository:** Vouchreel  
**Working directory:** `C:\SK7 Officials\SK7 Codebase\GitHub Sourced Projects\Vouchreel`  
**Branch:** `main` (working tree clean)  
**HEAD:** `ed1f658`  
**Assessment type:** Read-only design assessment. No files modified, no commits, no branches created.  
**Status:** Proposal only — awaiting owner review before implementation.

---

## 0. How to read this document

Every statement is labelled either **[OBSERVED]** (a fact verified against the current implementation at HEAD `ed1f658`) or **[PROPOSED]** (a recommendation for M2.6.1). No implementation has been done. This document is a design artifact only.

Sources inspected: `M2_5_ARCHITECTURE_RECONNAISSANCE.md`, `docs/architecture.md`, `vouchreel/browser.py`, `vouchreel/config.py`, `vouchreel/events.py`, `vouchreel/interfaces.py`, `vouchreel/effects.py`, `vouchreel/outcomes.py`, `vouchreel/cli.py`, `examples/workflow.yaml`.

---

## 1. Current capture capabilities

### 1.1 Browser launch and control [OBSERVED]

- `browser.py:32-36` `launch(playwright, project)`: launches Chromium via `playwright.chromium.launch()`, honoring `project.headless` and `project.browser_channel`.
- `browser.py:678-725` `PlaywrightCapture.capture(project, directory) -> CaptureResult`: the single capture entry point. It creates the output directory and a `keyframes/` subdir, launches the browser, creates a context with `viewport`, `device_scale_factor=1`, `record_video_dir` and `record_video_size`, sets `context.set_default_timeout(project.timeout_ms)`, installs `DOMEffects` via `context.add_init_script`, creates a page, navigates to `project.url`, then iterates `project.workflow` steps through `perform()`.
- `PlaywrightCapture.__init__(effects: BrowserEffects | None = None)` (browser.py:679): the effects provider is injectable at construction; defaults to `DOMEffects()`.
- Navigation uses `page.goto(url, wait_until="domcontentloaded")` (browser.py:503, 701).
- Context and browser are closed in a `finally` block; video is finalized via `page.video.path()` (browser.py:725).

### 1.2 Execution of configured actions [OBSERVED]

- `browser.py:471-520` `_execute_step()`: per authored step, it resolves the target (`page.locator(selector)`, `wait_for(state="visible")`, `scroll_into_view_if_needed()`, `bounding_box()`), takes a pre-action snapshot, emits `story_start`, moves the effects cursor to the box center, waits `cursor_duration`, optionally highlights, then dispatches the action:
  - `navigate`: `page.goto(urljoin(project.url, step.url or project.url))`
  - `click`: `effects.click(page)` then `target.click()`
  - `type`: `effects.click(page)` then `target.fill("")` then `target.press_sequentially(step.text, delay=55)`
  - `hover`: `target.hover()`
  - `select`: `effects.click(page)` then `target.select_option(value=step.text)`
  - `scroll`: `page.mouse.wheel(0, step.scroll_y)`
  - `wait`: no-op
- After the action it emits `action_performed`, then evaluates each assertion via `evaluate_assertion()` (kinds: visible, hidden, text, value, url), emitting `assertion_passed`/`assertion_failed`/`assertion_error`/`assertion_not_evaluated`.
- `browser.py:630-649` `perform()`: wraps `_execute_step`, classifies errors into `page_unavailable`/`target_missing`, emits terminal `outcome_captured`/`outcome_concluded`, applies `step.pause`, and emits `story_end`.
- The entire loop is driven by `project.workflow`, a pre-authored list of `Action` steps. There is **no** passive observation of user-driven interactions anywhere in the codebase.

### 1.3 Observation of browser interactions [OBSERVED]

- `browser.py:728-750` `explore(project)`: a one-shot, read-only DOM/accessibility inspection. It locates interactive elements (`a[href], button, input, select, textarea, [role="button"], [role="tab"], [contenteditable="true"]`) and returns tag, id, role, label, test_id, href, disabled, visible, box, plus `aria_snapshot()`. This is an inspection tool, not continuous observation.
- All other observation points are scripted: pre-action snapshot, per-assertion target descriptor, post-action snapshot, and outcome before/after descriptors — all gathered around authored steps, not around user actions.
- **Gap:** No page event listeners (`page.on("click", ...)` etc.), no in-page instrumentation for passive user-interaction capture, no aggregation of raw DOM events into steps.

### 1.4 Capture of targets, selectors and geometry [OBSERVED]

- `browser.py:292-325` `descriptor(...)`: builds the privacy-bounded descriptor — `selector`, `count`, `present`, `visible`, `box` (x/y/width/height rounded to 2 decimals), `tag`, `role`, `label`, `text`, `value`. `box` is `null` when absent/invisible; semantics gated by `CaptureOptions.semantics`.
- `browser.py:328-349` `DESCRIBE_SCRIPT`: in-page JavaScript extracting tag, role, label, text, value, type, autocomplete, name, id, placeholder from an element.
- `browser.py:352-370` `describe(page, selector, semantics, max_text)`: best-effort descriptor of the first match; never raises into the step (detached/invalid/timeout degrades to an empty descriptor).
- `browser.py:373-391` `snapshot(page, step, project)`: descriptors for the step target, all assertion selectors, all `observe` selectors, the `context_selector`, plus the sanitized URL.
- `browser.py:157-171` `framing(page, box, context_selector)`: unions the target box with the context layer box.
- `browser.py:394-405` `assertion_expected` / `assertion_payload`: sanitizes URL expectations before logging.

### 1.5 Event recording and timestamps [OBSERVED]

- `events.py:12-17` `Event(kind, time, step, data)`: JSONL envelope `{kind, time, step, data}`.
- `events.py:20-42` `EventLog`: append-only JSONL log; clock is `time.monotonic()` captured at construction; `now()` returns elapsed seconds rounded to 3 decimals; `align()` restarts the clock at a stable moment (called after first navigation in `browser.py:704`); `emit()`/`record()` append and persist each event.
- `events.py:9` `SCHEMA_VERSION = 2`: schema 2 is additive, marked by the `capture_meta` event; consumers treat a missing marker as schema 1.
- `events.py:45-82` `read_events(path)`: strict validation of envelopes on read; unknown keys ignored; malformed records raise `ValueError`.
- Event kinds emitted during capture: `capture_meta`, `navigation`, `step_started`, `story_start`, `action_performed`, `assertion_passed/failed/error/not_evaluated`, `outcome_captured`, `outcome_concluded`, `step_passed`, `step_failed`, `capture_complete` (browser.py:705-716).

### 1.6 Navigation and page state handling [OBSERVED]

- `browser.py:68-77` `page_available(page)`: checks `page.is_closed()` to detect a lost page.
- `browser.py:190-218` `sanitize_url(url)`: keeps origin and path; redacts query, fragment and user-info credentials; opaque schemes (`data:`, `javascript:`, `mailto:`, `tel:`, `sms:`) keep only scheme; malformed URLs handled via `_sanitize_malformed_url`.
- `browser.py:373` `snapshot` includes `"url": sanitize_url(page.url)`.
- Outcome payloads include before/after URL state (browser.py:559-582).

### 1.7 What is tied specifically to scripted execution [OBSERVED]

- The `perform()`/`_execute_step()` loop is driven exclusively by `project.workflow`. There is no code path that observes and records what a real user does in the browser.
- The `Action` model (config.py:43-65) is strict (`extra="forbid"`) with fixed action kinds (`navigate`, `click`, `type`, `scroll`, `hover`, `wait`, `select`) and fixed fields (`selector`, `text`, `url`, `scroll_y`, `caption`, `chapter`, `pause`, `zoom`, `highlight`, `assertions`, `keyframe`, `observe`). Every step except `navigate`/`wait`/`scroll` requires a selector; `type`/`select` require `text`.
- Assertions are part of every step — they are scripted verification points, not observations.
- `CaptureResult` (interfaces.py:9-13) holds `footage`, `events`, `duration` — oriented at a completed scripted capture, not an in-progress recording session.

---

## 2. Reusable components [OBSERVED + PROPOSED boundary]

The following existing components can be reused for interactive recording without modification:

| Component | Location | Reuse for recording |
|---|---|---|
| `Event` / `EventLog` / `read_events` | `events.py` | Append-only JSONL event log, aligned monotonic clock, strict read-back. The natural storage for captured interactions. |
| `CaptureResult` / `CaptureProvider` | `interfaces.py` | Boundary between capture and downstream consumers. A recording provider could return a `CaptureResult` whose events are the captured interaction stream. |
| `PlaywrightCapture` | `browser.py` | Browser launch/context/page lifecycle, navigation, `page.goto`, context closing. The recording session can reuse the same launch pattern. |
| `describe()` / `descriptor()` / `snapshot()` | `browser.py` | Target/selector/geometry/descriptor capture for any interacted element — the same privacy-bounded machinery. |
| `sanitize_url()` / `sanitize_text()` | `browser.py` | URL redaction for navigation events and any free-form diagnostic text. |
| `sensitive_field()` / `descriptor_value()` / `SENSITIVE_*` | `browser.py` | Sensitive-input classification for form values. |
| `framing()` | `browser.py` | Target + context geometry (useful if cursor/highlight context is later recorded). |
| `Project` / `Action` / `Assertion` / `load_project` | `config.py` | The generated workflow must validate against these strict Pydantic models and round-trip through YAML. |
| `outcomes_from()` / `read_events()` | `outcomes.py` / `events.py` | Plain-data replay of a captured log for review and validation. |
| `render_project()` | `cli.py` | The existing capture→render orchestration seam (injectable providers) can later execute a generated workflow. |

**Components tied to scripted execution, NOT directly reusable as-is:** `perform()`, `_execute_step()`, the assertion loop, `story_start`/`story_end` framing, keyframe screenshots, and the `Action`-step payload vocabulary (caption, chapter, pause, zoom, assertions). These assume an authored step list, not observed user behavior.

---

## 3. Gaps for interactive recording [PROPOSED]

| Gap | Detail |
|---|---|
| No passive user-interaction observation | No page event listeners or in-page instrumentation to capture clicks, input, selection, navigation as they happen. |
| No interaction event model | No event kinds for user actions (`user_click`, `user_input`, `user_navigation`, ...). The existing vocabulary is author/action-centric (`story_start`, `action_performed`, `assertion_*`). |
| No session identity | `EventLog` has no session/run ID; events carry only `kind`, `time`, `step`. Future AV sync needs a stable session identifier shared by events, screen footage and audio. |
| No step aggregation | Raw DOM events (mousemove, keydown, multiple clicks) must be filtered, debounced and grouped into coherent workflow steps. No such logic exists. |
| No generated-workflow path | No code converts captured interactions into a `Project`/`Action` list or writes workflow YAML. |
| No review surface | No mechanism to inspect, filter, reorder or edit captured interactions before generating a workflow. |
| Pause/resume | Not present; the capture runs to completion or fails. Unclear whether justified for M2.6.1 (see section 6). |

---

## 4. Proposed recording architecture [PROPOSED]

### 4.1 Design principles

1. **Extend in place (AD-001 style):** Reuse `EventLog`, `CaptureResult`, `CaptureProvider`, `PlaywrightCapture` browser lifecycle, `describe()`/`sanitize_url()`/`sensitive_field()`. Do not introduce speculative abstractions (no AV stream model, no plugin registry, no second execution engine).
2. **Structured interaction stream only for M2.6.1:** No audiovisual recording. Keep future AV compatibility in the data model (timestamps, session identity, extensible `data` dict) but implement nothing for it.
3. **Not every browser interaction becomes a step:** Filter, debounce, and aggregate. The user reviews before generation.
4. **Preserve YAML compatibility:** Generated output must validate via `config.load_project` / `Project.model_validate` and round-trip through `yaml.safe_dump`.
5. **No schema migration:** Reuse the existing `Event` envelope `{kind, time, step, data}` and schema-2 marker. No new schema version unless a concrete requirement is demonstrated.

### 4.2 Component sketch (proposed, not implemented)

A recording session would layer on top of the existing browser lifecycle:

```
User interacts with browser
        v
[Playwright page] --passive listeners--> [Interaction observer] --filter/aggregate--> [Interaction log (EventLog)]
        v                                                    v
Browser lifecycle (launch/goto/close)                [Review: list/filter/edit interactions]
        v                                                    v
[Generate workflow] --> [Project YAML] --> [render_project executes it]
```

- **Browser session:** Reuse `PlaywrightCapture`-style launch (or a thin recording variant). Keep the page alive for the duration of the session; install passive listeners on navigation start.
- **Interaction observer:** In-page instrumentation installed via `context.add_init_script` (same pattern as `DOMEffects.install`) plus Playwright page-level listeners (`page.on("framenavigated")`, etc.). Emits structured events into an `EventLog`.
- **Interaction log:** JSONL via `EventLog`, clock aligned at first navigation (`log.align()`), same envelope as scripted captures.
- **Interaction model:** New event kinds for user actions, carried in `event.data`. Fields: interaction type, target selector, descriptor (box/tag/role/label), input value (privacy-bounded), timestamp, navigation URL.
- **Aggregator:** Groups related events into candidate steps (e.g., a click followed by typing in the same field = one `type` step; rapid repeated clicks = one `click`). Emits candidate steps for review.
- **Workflow generator:** Converts reviewed candidate steps into `Action` objects, validates via `Project`, writes YAML.

### 4.3 Layers and boundaries [PROPOSED]

| Layer | Responsibility | Reuses | New |
|---|---|---|---|
| Browser session | Launch, context, page, navigation, close | `PlaywrightCapture`, `launch`, `viewport` | Recording-session wrapper (start/stop) |
| Interaction observer | Listen to user DOM events, emit events | `EventLog`, `describe`, `sanitize_url`, `sensitive_field` | In-page listener script, page-level listeners, new event kinds |
| Aggregator | Filter/debounce/group events into candidate steps | — | Step aggregation logic |
| Review | Present candidates, allow edit/delete/reorder | `read_events`, `outcomes_from` | Review data model (no visual editor) |
| Generator | Convert candidates to `Project` YAML | `config.py` (`Project`, `Action`, `load_project`), `yaml.safe_dump` | Mapping logic, YAML writer |

---

## 5. Interaction-to-workflow mapping [PROPOSED]

### 5.1 Direct mappings (recorded interaction → existing `Action.action`)

| User interaction | Existing step type | Notes |
|---|---|---|
| Click on activatable element | `click` | Requires a stable selector. |
| Text typed into input/textarea | `type` | Text value captured; privacy-bounded (section 7). |
| Option chosen in `<select>` | `select` | `text` = selected value. |
| Navigation (URL change) | `navigate` | `url` = destination; `selector` may be null. |
| Hover (if retained after filtering) | `hover` | Likely noise; candidate for exclusion. |
| Scroll | `scroll` | `scroll_y` from delta; likely noise; candidate for exclusion. |
| Pause between interactions | `pause` on a step | Derived from inter-action gap, not a direct interaction. |

### 5.2 Interactions requiring additional representation [PROPOSED]

| Interaction | Issue | Disposition for M2.6.1 |
|---|---|---|
| Double-click / multi-click | No existing action kind | Treat as single `click`; defer dedicated representation. |
| Keyboard shortcuts / modifiers | No existing action kind | Not mappable; exclude unless explicitly reviewed. |
| Drag-and-drop | No existing action kind | Not mappable; exclude. |
| Focus/blur without input | No semantic workflow meaning | Exclude as noise. |
| Right-click / context menu | No existing action kind | Exclude. |
| File upload | Value = file path (sensitive-ish) | Capture selector only; defer value handling. |
| Contenteditable editing | Ambiguous target/value | Exclude initially; revisit after selector strategy proven. |

### 5.3 Selector and target recording [PROPOSED]

- Reuse `describe()` to capture selector + descriptor (box, tag, role, label, count, present, visible) for each interacted element.
- Selector stability strategy (proposed): prefer `id`, then `data-testid`, then `aria-label`/accessible name, then role-based CSS, then a generated path. This is a recording-time concern; the stored `selector` string is what `perform()` later resolves.
- Geometry (`box`) captured via the same bounding-box machinery, rounded to 2 decimals as today.

### 5.4 Assertions on generated steps [PROPOSED]

Generated workflows should be replayable and self-verifying. Proposed default: each generated step gets a minimal assertion matching the interaction:
- `click` → `visible` assertion on the target selector (post-interaction).
- `type` → `value` assertion with the typed value (privacy permitting).
- `select` → `value` assertion.
- `navigate` → `url` assertion (sanitized).

These are defaults; the review step lets the user adjust or remove them. This keeps generated workflows consistent with the existing execution model (every step in `examples/workflow.yaml` has assertions).

### 5.5 YAML compatibility [PROPOSED]

- Generated output is a `Project` YAML identical in shape to `examples/workflow.yaml`: `url`, `browser_channel`, `headless`, `viewport`, `branding`, `visuals`, `context_selector`, `capture`, `opening`, `closing`, `workflow: [Action, ...]`.
- Serialization via `Project.model_dump()` + `yaml.safe_dump`; validation via `Project.model_validate` / `load_project`. Round-trip guaranteed by Pydantic strict mode.
- No changes to `config.py` required for M2.6.1 (no new fields, no schema migration).

---

## 6. Recording lifecycle [PROPOSED]

### 6.1 Proposed lifecycle (simple, minimal)

1. **Start recording** — launch browser, install interaction observers, navigate to the start URL, begin the event log with clock aligned at first navigation.
2. **Perform interactions** — user drives the application normally; observer passively logs candidate interactions.
3. **Stop recording** — stop observers, close browser, finalize the event log.
4. **Review captured interactions** — present the interaction list (selector, action type, value masked where sensitive, timestamp); allow the user to delete, reorder, or edit candidates. No visual editor — text/YAML-level review is sufficient for M2.6.1.
5. **Generate workflow** — convert reviewed candidates to `Action` steps, write `Project` YAML.

### 6.2 Pause/resume

**[PROPOSED] Deferred.** The explicit task guidance says "Do not add lifecycle complexity without a concrete need." A single start→stop session is the simplest viable model. Pause/resume can be revisited if review shows long sessions need interruption. No pause/resume code in M2.6.1.

### 6.3 Review vs. generation boundary [PROPOSED]

- Review operates on captured interactions (raw events + candidate steps), not on the final YAML. This keeps review independent of the workflow schema.
- Generation is deterministic given a reviewed candidate list: map → validate → write YAML. The user can regenerate after changing the review.

---

## 7. Privacy and sensitive-input handling [OBSERVED + PROPOSED]

### 7.1 Existing privacy machinery (reused as-is) [OBSERVED]

- `browser.py:238-280` `sensitive_field(raw)`: conservative heuristic over input `type`, `name`, `id`, `autocomplete`, `label`, `placeholder`. Sensitive types: `password`, `email`, `tel`. Sensitive tokens and pairs cover OTP, token, secret, session id, SSN, IBAN, CVV, card number, etc. Deliberately defensive (false positives and negatives acknowledged in `docs/architecture.md:82`).
- `browser.py:283-289` `descriptor_value(raw)`: returns form `value` only for `input`/`select`/`textarea` and only when not sensitive; otherwise `None`.
- `browser.py:292-325` `descriptor(...)`: `value` is `null` for sensitive fields; `text` is `null` for secret fields when semantics=`text`; hidden elements expose no label/text/value.
- `browser.py:190-218` `sanitize_url()`: redacts query/fragment/credentials; preserves origin/path.
- `docs/architecture.md:88`: privacy limits are deliberate and documented — no HTML/DOM/cookies/storage/network collection; truncation is not anonymization; the event log is written to disk by design.

### 7.2 Proposed recording-specific rules [PROPOSED]

- Apply the same `sensitive_field()` classification to captured input values: sensitive values are stored as `null` (or a marker such as `"<redacted>"`) in the interaction event and are never written into generated `Action.text`.
- Non-sensitive form values may be captured and used to generate `type`/`select` steps, clipped via `clip_text()` to `capture.max_text` (default 120, max 1000).
- Navigation URLs sanitized via `sanitize_url()` before being stored in `navigate` step `url` or in navigation events.
- No page HTML, cookies, storage or network data is captured — consistent with the existing boundary.
- The review step must show the user exactly what will be persisted (including masked values) before workflow generation, so sensitive data cannot be accidentally committed to a workflow file.

### 7.3 What is NOT addressed in M2.6.1 [PROPOSED]

- No anonymization, no encryption at rest, no opt-in/opt-out consent UI beyond the review step. These follow the existing posture ("the event log is written to disk by design").

---

## 8. Audiovisual synchronization considerations [PROPOSED]

M2.6.1 implements neither AV recording nor a second execution engine. The structured model should still preserve what future AV sync will need, without speculative abstractions:

| Future AV need | What the structured model preserves | Status in M2.6.1 |
|---|---|---|
| Event ↔ screen footage alignment | Monotonic, aligned event clock (`EventLog.align()` at first navigation), millisecond-resolution timestamps | Existing, reused |
| Event ↔ cursor activity alignment | Per-interaction timestamps + target box geometry | Existing descriptor machinery, reused |
| Session identity (events + footage + audio share one session) | None currently — `Event` has no session/run ID | **Gap**: add a session identifier to the recording session (not necessarily to the `Event` envelope unless required) |
| Narration/audio event correlation | Timestamps on all interactions | Existing |
| Extensibility for AV-specific event kinds | `event.data` dict is extensible; schema-2 is additive | Existing envelope supports it |

**Explicitly not done:** no screen recording, no audio capture, no AV sync logic, no timestamp model beyond `time.monotonic()`, no session-tracking abstraction beyond what is needed to group one recording's events.

---

## 9. Proposed implementation slices

Each slice is smallest-practical, testable, and additive. No visual workflow editor in this milestone.

### Slice 1 — Interaction observation layer

- **Purpose:** Capture raw user interactions (clicks, input, selection, navigation) from a live browser page into structured events.
- **Files likely to change:** New module `vouchreel/recording.py` (or `vouchreel/interaction.py`); `vouchreel/browser.py` (add a recording variant of the browser session or reuse `PlaywrightCapture` with listener hooks); possibly `vouchreel/events.py` only if new event kinds need registration (prefer not — `data` dict is extensible).
- **Existing functionality reused:** `PlaywrightCapture` browser lifecycle, `context.add_init_script` pattern (from `DOMEffects.install`), `EventLog`, `describe()`, `sanitize_url()`, `sensitive_field()`.
- **New functionality required:** In-page listener script (click/input/change/select/navigation), Playwright page-level listeners (`page.on`), new event kinds (e.g., `interaction_click`, `interaction_input`, `interaction_navigation`), event payload shape.
- **Tests and acceptance criteria:** Unit tests for listener payload construction with mocked page; real-browser test capturing a click and input into a `events.jsonl`; assert event kinds and timestamps present; assert sensitive values masked.
- **Risks:** Listener overhead on the page; selector stability for dynamically generated elements; cross-origin/iframe limits (same as existing `window !== window.top` guard in `effects.py:32`).
- **Explicit deferrals:** AV recording, keyboard shortcut capture, drag-and-drop, double-click distinction.

### Slice 2 — Interaction aggregation and candidate steps

- **Purpose:** Filter, debounce and group raw interaction events into candidate workflow steps; expose them for review.
- **Files likely to change:** `vouchreel/recording.py` (aggregator); possibly `vouchreel/cli.py` (review command skeleton).
- **Existing functionality reused:** `EventLog` / `read_events` for playback of captured interactions.
- **New functionality required:** Aggregation rules (e.g., click+type in same field → one `type` step; gap threshold → `pause` on step), candidate-step data model, review presentation (text/JSON).
- **Tests and acceptance criteria:** Unit tests for aggregation rules on synthetic event sequences; assert candidate steps map to valid `Action` shapes; assert noisy events (hover, scroll) are excluded by default.
- **Risks:** Over-aggregation loses user intent; under-aggregation creates too many steps. Mitigated by the review step.
- **Explicit deferrals:** Visual review editor; pause/resume; multi-step macros.

### Slice 3 — Workflow generation and YAML output

- **Purpose:** Convert reviewed candidate steps into a `Project` YAML that validates and replays through the existing pipeline.
- **Files likely to change:** `vouchreel/recording.py` (generator); `vouchreel/config.py` only if a generation helper is needed there (prefer keeping config untouched).
- **Existing functionality reused:** `Project`, `Action`, `Assertion`, `load_project`/`model_validate`, `yaml.safe_dump`, `describe()`-derived selectors, `sensitive_field()` for value masking, `render_project()` for eventual execution.
- **New functionality required:** Mapping logic (interaction → `Action`), default assertions per step type, YAML writer, validation before write.
- **Tests and acceptance criteria:** Generate a workflow from a captured log; assert `load_project()` accepts it; assert `render_project()` can execute it end-to-end (real browser); assert sensitive values are `null`/`redacted` in output.
- **Risks:** Generated selector may not resolve on replay (page changed); timing gaps misestimated as `pause`. Mitigated by review and by reusing the existing assertion/failure model.
- **Explicit deferrals:** Editing generated YAML in a visual editor; schema migration; new `Action` kinds.

### Slice 4 — Recording lifecycle CLI

- **Purpose:** Expose start/stop/review/generate through the CLI (thin adapter over the Python API).
- **Files likely to change:** `vouchreel/cli.py` (new `record` command or subcommands); `vouchreel/__init__.py` if a public API is added.
- **Existing functionality reused:** `render_project()` orchestration seam, `typer` CLI patterns.
- **New functionality required:** `vouchreel record` (start session, wait for user stop, review, generate), output directory management.
- **Tests and acceptance criteria:** CLI help renders; `vouchreel record --help` works; end-to-end test (mocked browser) produces a valid workflow YAML.
- **Risks:** CLI session management (long-running process) complexity; output-directory emptiness rule conflicts with a session that writes incrementally.
- **Explicit deferrals:** Pause/resume; interactive TUI; `--resume` on a prior session.

---

## 10. Risks and deferred capabilities [PROPOSED + OBSERVED]

### Risks

- **Selector instability:** A captured selector (e.g., a generated CSS path or dynamic `id`) may not resolve when the generated workflow is replayed later. Mitigation: prefer stable attributes (`id`, `data-testid`, `aria-label`, role) and surface resolution failures during review/generation.
- **Listener overhead:** In-page JS listeners add runtime cost to the user's browsing. Keep listeners minimal and delegate to `page.on` where Playwright supports it natively.
- **Mapping ambiguity:** Not every interaction maps cleanly to an `Action`. The review step is the safety valve; generation must not auto-commit ambiguous interactions.
- **Privacy false negatives:** `sensitive_field()` is heuristic; a secret in an innocuously-named field could be captured. The review step must show values before persistence.
- **No replayable timing:** `pause` values derived from inter-action gaps are estimates; replay timing may differ from the original session. This is acceptable — the existing model treats `pause` as a reading/authoring pause, not a precise timer.

### Deferred capabilities (explicitly not in M2.6.1)

- No audiovisual recording (screen, cursor, microphone, application audio).
- No second execution engine; the existing `PlaywrightCapture`/`perform()` engine remains the only runner.
- No visual workflow editor; review is text/YAML-level.
- No pause/resume in the recording lifecycle.
- No schema migration and no new `SCHEMA_VERSION`.
- No new dependencies.
- No plugin/MCP/entry-point work; no extension registry.
- No TTS or narration.
- No repository-wide refactoring; no changes to `render.py`, `effects.py`, or `outcomes.py` behavior.
- No Git operations.

### Acceptance criteria for M2.6.1 (overall)

1. A user can start a recording session against a URL, perform clicks, text input, selection and navigation, and stop the session.
2. Captured interactions are persisted as JSONL events via the existing `EventLog`, with timestamps and privacy-bounded selectors/values.
3. Captured interactions can be converted into a `Project` YAML that passes `load_project()` validation.
4. The generated workflow can be executed end-to-end by `render_project()` / `PlaywrightCapture` (replay) and produces `step_passed` events.
5. Sensitive input values are never written into generated `Action.text` and are masked in the event log.
6. All 232 existing tests continue to pass; no existing behavior changes.

---

## End of assessment

This document is a design proposal only. No code has been changed. Stop here and await owner review before implementation.