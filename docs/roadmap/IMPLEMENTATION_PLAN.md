# Vouchreel Product Roadmap & Implementation History

## Status

- DF-01 through DF-06: Completed historical DemoForge work.
- M2.6 through M2.9: Completed Vouchreel milestones.
- M2.10: In progress — Release Readiness and Community Edition v0.2.0.
- M2.11: Planned — MCP Integration.

## Completed historical DemoForge work (DF-01 – DF-06)

- DF-01: Installable package, all ten Typer commands, strict YAML validation, structured execution events and provider interfaces.
- DF-02: Chromium session, DOM/accessibility exploration, interactive target bounds, navigation, click, type, scroll, hover, wait, select and assertions.
- DF-03: Animated cursor and ripple, target highlighting, eased zoom and pan, benefit-led captions, chapter headings, reading pauses and branded bookends.
- DF-04: Continuous Playwright browser video recording, FFmpeg H.264 composition, 1080p/30 FPS, SRT captions, keyframe screenshots and decode validation.
- DF-05: Relay sample workspace and reusable YAML workflow. The first 70.97-second render passed 10 steps and 8 assertions and decoded successfully. It was opened in Windows Media Player and inspected using extracted video frames.
- Editable package installation succeeded. All 13 automated tests passed, including live exploration and a failed assertion with recorded diagnostics.
- Final revised render adds status update, improves dashboard framing and removes recorder tail padding. The 75.53-second video passed 11 workflow steps, 10 assertions and a full decode check.
- Final video opened in Windows Media Player and sampled frames inspected. See [execution and validation report](../validation.md).
- DF-06: Independent baseline validation and presentation refinement on `feat/df-06-presentation-refinement`.
  - Event clock is re-based at the first painted page; measured event/footage offset dropped from about 0.19 s to about 0.07 s.
  - Camera frames union the target with an open modal dialog, enforce a minimum context size, pad the frame and clamp the zoom to what keeps that frame visible.
  - Zoom and focal point are keyframed with cosine easing that holds through adjacent scenes instead of dipping back to 1.
  - Captions are bottom-anchored, adaptively sized, explicitly wrapped and diagnosed for overflow; chapter and caption are stacked from measured line heights.
  - Captions are held across inter-scene gaps (1.23 s of previously blank time in the Relay run) and the body fades out after the final reading pause.
  - `visual-report.json` records camera crops, caption fit, card fit, idle time and reading-pace warnings.
  - Revised Relay walkthrough: 77.20 s, 1920×1080 at 30 FPS, 11 steps, 10 assertions, full decode, zero visual warnings. 33 automated tests pass.

## Completed Vouchreel milestones (M2.6 – M2.9)

- M2.6: Passive browser recording, event aggregation/inspection and candidate workflow generation (`record`, `inspect`, `generate`), with strict YAML output and explicit selector-based authoring.
- M2.7: Presentation and optional narration: multi-cue captions, camera easing and per-action transitions, element-anchored annotations, optional audio/narration planning and composition, and explicit `narrate --provider` synthesis. An M2.7 acceptance audit was completed with notes.
- M2.8: Standalone workflow verification: additive assertion observations, pure deterministic `verification-report.json` builder/writer, render-free verification execution with continued assertions and safe stopping, and `vouchreel verify`. Candidate assertion propagation was deferred to M2.9.
- M2.9: Extension architecture completed: candidate assertion propagation (M2.8 Slice 4), shared explicit provider resolution with narration class-loading fix, `render`/`verify` CLI provider options, and documented/contract-tested extension interfaces.

## In progress

### M2.10 — Release Readiness and Community Edition v0.2.0

Release-readiness work for the first public Community Edition release: establishing the 0.2.0 product identity and version, MIT licensing and package metadata, CLI version reporting, documentation organization and release validation. The release has not been published.

## Planned

### M2.11 — MCP Integration

Next planned milestone after release readiness. It covers MCP (Model Context Protocol) integration on top of the existing workflow, event and verification data. Detailed design and scope will be defined during that milestone.

## Pending extensions

- Automatic story drafting, multi-page and cross-origin frame automation, and broader browser compatibility.
- Semantic (model-based) visual review. Current validation is geometric and frame-sampled.

## Known limitations

- Single-page desktop Chromium walkthroughs; browser recordings are silent and multi-tab stories remain future extensions. Audio and narration are supplied through project configuration or explicit narration synthesis.
- A residual synchronization offset of roughly one to three frames remains because the recorder's first frame timestamp is not exposed by Playwright.
- Caption metrics are estimated with Pillow using the configured font (Arial fallback); an exotic font may wrap differently in libass.
- Visual diagnostics are advisory. They are written to the report and shown by the CLI but do not fail a render.
- Workflows are authored via YAML or generated from reviewed recorded interactions (`record`, `inspect`, `generate`). Automatic story drafting and dynamic plugin discovery remain deferred.
- Initial visual effects target top-level documents and native modal dialogs. Cross-origin frame overlays are pending.
- Visual review is performed on extracted frames. No automated semantic check exists for arbitrary layouts.
