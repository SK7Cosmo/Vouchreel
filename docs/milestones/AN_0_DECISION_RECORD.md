# Vouchreel M2.10 — Assisted Narration: AN-0 Decision Record

**Status:** Owner decisions approved — implementation authorized  
**Milestone:** M2.10 Release Readiness  
**Scope:** Assisted Narration, AN-1 through AN-6  
**Date:** 2026-12-30

## 1. Product direction

Implement sidecar-driven Assisted Narration so developers can produce narrated walkthroughs without speaking live.

The workflow must support:

1. Recording browser interactions and processing workflow evidence.
2. Drafting narration deterministically from available evidence or importing a user-written script.
3. Reviewing, editing and regenerating narration.
4. Explicitly approving the script and selected audio strategy.
5. Generating speech locally or importing prerecorded audio.
6. Mapping narration segments to workflow steps.
7. Previewing audio and timing before final rendering.
8. Validating timing again during final render.

No microphone, mandatory AI-provider key, mandatory cloud service or large mandatory model dependency.

## 2. Approved owner decisions

| Decision | Approved direction |
|---|---|
| Managed narration overflow | Strict block by default. Explicit, approved spill is the only exception. |
| Legacy narration overflow | Block rendering when narration exceeds its allowed window. |
| Uploaded audio | Copy audio into the project by default. |
| Local TTS strategy | Benchmark SAPI5 and Kokoro before selecting the recommended default. |
| Preview | Audio-only preview plus timing plan/table is sufficient for v1. |
| Full A/V draft preview | Deferred. Use the normal final render. |
| AI script-provider seam | Include as an optional, explicitly invoked capability. |
| Kokoro local engine | Include as an optional engine, subject to benchmark, installation and licensing validation. |
| Caption projection | Defer automatic narration-to-caption projection. Keep existing captions/cues independent. |
| Model distribution | Do not bundle neural TTS models in the base package or wheel. |
| Self-Demo | Remains deferred until Assisted Narration is complete. |
| MCP | Out of scope for Assisted Narration. |

## 3. TTS benchmark gate

Evaluate both candidates using the same short narration script and comparable output settings:

- **SAPI5:** `pyttsx3`, Windows-native installed voices, optional `tts-sapi` extra.
- **Kokoro:** sherpa-onnx with Kokoro-82M int8, optional `tts-sherpa` extra and user-provided model files.

Evaluate:

- Naturalness and intelligibility.
- Pronunciation and pacing.
- Voice consistency.
- Synthesis reliability on Windows/Python 3.12.
- Installation and setup friction.
- Runtime and resource consumption.
- Dependency and model licensing obligations.

Do not select the default based on technical convenience alone.

SAPI5 is the lightweight candidate; Kokoro is the quality candidate. Select the recommended default only after listening to both. Preserve the ability to choose either explicitly. If one fails validation, document the result rather than silently falling back.

## 4. R-08 overflow policy

The earlier M2.10 trim/fade decision is superseded by this decision.

For both managed and legacy narration:

- Never silently truncate narration.
- Never silently allow audio to bleed beyond its permitted window.
- Block rendering when audio exceeds the allowed window.
- Managed narration may support an explicit per-segment `overflow: spill` exception after approval.
- Spill must remain within total video duration and be reported accurately.
- Final render must recalculate timing from fresh capture data and block if timing drift introduces overflow.

No automatic speed-up, sentence removal or scene extension.

## 5. Uploaded audio

- Copy imported audio into the project by default.
- Validate and probe the copied audio.
- Record its content hash and duration.
- Include uploaded audio in approval integrity checks.
- Use the same alignment, preview and render pipeline as generated TTS.
- Uploaded audio must work without a configured TTS engine or provider.

## 6. Architecture and compatibility

- Preserve the existing `NarrationProvider.synthesize(text, directory) -> Path` contract.
- Preserve existing `vouchreel narrate --provider` functionality.
- Reuse `Action.narration` and `Action.narration_offset`.
- Keep the main project YAML schema unchanged where possible.
- Store managed narration state in versioned project-relative sidecars:
  - `narration/script.yaml`
  - `narration/approval.json`
  - `narration/audio.json`
  - `narration/plan.json`
- Use strict models, canonical approval hashes, atomic writes and staged synthesis.
- Keep existing captions and cues independent of spoken narration.

## 7. Approved implementation sequence

1. **AN-1 — Script artifacts, deterministic drafting, import, review and approval.**
2. **AN-2 — Synthesis orchestration, uploaded audio and SAPI adapter.**
3. **AN-3 — Timeline planning, audio-only preview, overflow enforcement and render integration.**
4. **AN-4 — Optional AI ScriptProvider seam.**
5. **AN-5 — Optional Kokoro/sherpa-onnx engine, subject to benchmark and licensing validation.**
6. **AN-6 — Documentation, integration tests, acceptance evidence and release hardening.**

AN-4 and AN-5 may proceed independently once their dependencies are ready. AN-6 includes documentation and release-gate work; automatic caption projection remains deferred.

Assisted Narration is included in the M2.10 workstream and must be completed before resuming Slice 3 Self-Demo.

## 8. Explicit exclusions

- MCP integration.
- Full A/V draft rendering.
- Forced alignment or automatic speech recognition.
- Automatic caption projection.
- Bundled or automatically downloaded neural TTS models.
- New mandatory cloud services or AI credentials.
- Unrelated refactoring or changes to existing provider contracts.
- Commits, pushes, merges, tags or publication without explicit owner approval.

**AN-0 exit:** Owner decisions recorded. Proceed to AN-1. 