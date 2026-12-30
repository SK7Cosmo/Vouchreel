# Vouchreel M2.10 — AN-5 Optional Kokoro/sherpa-onnx TTS Architecture Reconnaissance

**Status:** Read-only reconnaissance; no source, tests, dependencies or configuration were modified  
**Milestone:** M2.10 Release Readiness — Assisted Narration (AN-5)  
**Date:** 2026-12-30  
**Repository state:** `feature/m2.10-release-readiness` at `d143760` (implemented AN-3), clean working tree before this document  
**Scope:** Design for an optional local Kokoro TTS engine using `sherpa-onnx`, behind `vouchreel[tts-sherpa]`, with user-provided model files and explicit selection.

**Verification legend**

- **[Verified]** — observed in the repository, installed packages, PyPI/GitHub metadata or upstream source on 2026-12-30.
- **[Proposed]** — implementation design recommended by this reconnaissance; not implemented.
- **[Assumption]** — expected behaviour that still needs confirmation by tests/smoke run.

## Recommendation

Implement AN-5 as a second first-class local engine named **`sherpa`** (extra `tts-sherpa`) that implements the existing `NarrationProvider.synthesize(text, directory) -> Path` protocol, with a dedicated, lazily imported adapter (`vouchreel/tts_sherpa.py`). Keep SAPI5 (`sapi`) and the third-party escape hatch (`provider`) unchanged.

Key design decisions proposed here:

1. **No model bundling, no downloads, no network.** The user supplies an extracted Kokoro model directory. Vouchreel validates and reads only local files.
2. **Explicit engine, voice and model binding in approval.** `engine: "sherpa"`, required numeric speaker ID in `voice`, and a required `model_dir` option plus explicit `lexicon` file list are all included in the existing TTS settings digest and synthesis/cache keys.
3. **Primary model profile: `kokoro-int8-multi-lang-v1_1`** (or `v1_0`) because `sherpa-onnx` 2.0.4 requires a lexicon for text generation. The English-only `kokoro-int8-en-v0_19` archive has no lexicon and is not usable as-is with the current runtime.
4. **No silent fallback.** Missing dependency, model files, invalid options, or an out-of-range speaker ID fail before staging; the engine never falls back to SAPI, `provider`, or speaker ID 0.
5. **SAPI and doctor compatibility preserved.** Existing SAPI diagnostics, approval hashes, cache keys, and tests remain valid; `sherpa` adds a separate diagnostic branch that is always `PASS`/`WARNING`, never `FAIL`.

---

## 1. Current-state evidence

### 1.1 Protocol and SAPI baseline

| Area | Verified facts (file and lines) | Consequence for AN-5 |
|---|---|---|
| Narration protocol | `vouchreel/interfaces.py:75-90` defines `@runtime_checkable class NarrationProvider(Protocol)` with `synthesize(self, text: str, directory: Path) -> Path`. Docstring requires failures to raise clear errors and prohibits implicit fallback providers. | The sherpa engine must plug into this protocol unchanged; no new interface is required. |
| SAPI engine constant and hints | `vouchreel/tts.py:23-28` defines `SAPI_ENGINE = "sapi"`, `SAPI_INSTALL_HINT` mentioning `vouchreel[tts-sapi]` and `pyttsx3>=2.99,<3`, and `_SAPI_ALLOWED_OPTIONS = frozenset({"rate", "volume"})`. | Mirror this structure for sherpa: engine constant, install hint for `vouchreel[tts-sherpa]`, explicit allowed-options set. |
| Lazy dependency | `vouchreel/tts.py:82-101` (`_load_pyttsx3`) checks `sys.platform != "win32"`, then imports `pyttsx3`, mapping `ImportError` and other exceptions to `SapiTtsError` with the install hint. `vouchreel/tts.py:201-203` fails fast before staging when `engine_factory is None`. | `sherpa_onnx` must only be imported inside a loader function in `tts_sherpa.py`; module import and base CLI must not load it. |
| Option validation | `vouchreel/tts.py:35-69` (`validate_sapi_options`) rejects unknown options, requires `rate` int 0–500 and `volume` number 0–1, rejects booleans, and returns a plain dict without importing the optional dependency. | Add an equivalent pure `validate_sherpa_options` that rejects typos and unknown keys without importing `sherpa_onnx`. |
| Voice selection | `vouchreel/tts.py:120-167` enumerates SAPI voices; `vouchreel/tts.py:221-268` matches the approved voice by exact id/name (case-insensitive fallback), rejects ambiguous/missing matches, and explicitly says “No fallback voice is used”. | Kokoro has no SAPI-style voice enumeration: Python API exposes only `num_speakers`, not speaker names (see §3). Use an explicit numeric speaker ID and fail if out of range. |
| Synthesis + output validation | `vouchreel/tts.py:270-314` validates non-empty text, creates destination dir, writes `sapi-<uuid>.wav`, checks existence/size, validates with `probe_audio`, unlinks partial files on any error, and disposes the engine in `finally`. | Follow the same staging/probe/cleanup pattern with `sherpa-<uuid>.wav`; write WAV locally without adding numpy/soundfile. |
| Shared audio probe | `vouchreel/audio_probe.py:72-141` (`probe_audio`) requires FFmpeg via `render.ffmpeg_path()`, verifies the file exists, is non-empty, has a positive finite duration and an audio stream, runs a full decode check, and returns `AudioProbe(duration_s, codec, sample_rate, channels, size_bytes)`. | Every sherpa WAV is validated by the same probe; FFmpeg remains required for synthesis validation and final render. |

### 1.2 Configuration, approval and cache binding

| Area | Verified facts (file and lines) | Consequence for AN-5 |
|---|---|---|
| Engine literal | `vouchreel/narration_script.py:194-201`: `TtsConfig` is a strict model (`_StrictModel`, `extra="forbid"`, `strict=True` at lines 104-105) with `engine: Literal["sapi", "provider"]`, optional `provider_spec`, optional `voice`, `options: dict[str, Any]`, and `settings_sha256`. | Add `"sherpa"` to the literal. Keeping model fields unchanged avoids invalidating existing approvals. |
| Settings digest | `vouchreel/narration_script.py:176-191` (`tts_settings_sha256`) hashes `{engine, provider_spec, voice, options}` using canonical JSON; `_normalised_tts_options` at lines 143-173 accepts option names matching `[A-Za-z][A-Za-z0-9_.-]*` and values bool/int/finite float/non-empty string. | Store model directory, model filename, lexicon list, FST list and speed in `options`; they are automatically hash-bound without changing the digest shape for existing SAPI/provider approvals. |
| Engine-specific validation | `vouchreel/narration_script.py:218-245`: `sapi` rejects `provider_spec`, requires `voice`, and calls `validate_sapi_options`; `provider` requires `provider_spec`; then verifies `settings_sha256`. `create_tts_config` at lines 248-273 builds the digest and model. | Add a `sherpa` branch: reject `provider_spec`, require explicit numeric `voice`, validate options with `validate_sherpa_options`. |
| Approval digest | `vouchreel/narration_script.py:667-671` excludes `approval_sha256` and omits `tts` only when `None`; the approval schema version is `1` (`APPROVAL_SCHEMA_VERSION`, line 64). | `tts` already round-trips through approval integrity; no schema-version bump appears necessary because `TtsConfig` is extended additively. Old Vouchreel versions would reject `engine: "sherpa"`, which is expected forward incompatibility. |
| Provider construction | `vouchreel/narration.py:703-736` (`_build_approved_provider`) builds `SapiTtsProvider` for `sapi`, `resolve_narration_provider` for `provider`, and raises `NarrationError` for anything else. It currently receives only `tts`, not the project directory. | Add a `sherpa` branch and pass the project directory so relative `model_dir` values resolve consistently. |
| Staging validation | `vouchreel/narration.py:739-778` (`_synthesize_to_staging`) calls `provider.synthesize`, rejects non-`str`/`Path` returns, resolves relative returns inside the staging step directory, rejects paths outside staging, verifies the file exists, and probes the audio. | No changes needed; the adapter must return a `Path` inside the supplied directory. |
| Cache and synthesis keys | `vouchreel/narration.py:781-820` (`_cache_hit`) checks `source == "generated"`, step, `synthesis_key`, `text_sha256`, `settings_sha256`, `engine`, `provider_spec`, `voice`, `options`, file SHA-256 and probe duration. `synthesize_project` computes the key at lines 963-973 from text plus all TTS fields; `AudioEntry` records them at lines 1050-1067 (`AudioEntry` model fields at lines 232-247). | Sherpa settings are bound automatically through `engine`, `voice`, and `options`; no cache format change is needed. |
| Approval-before-provider gate | `vouchreel/narration.py:850-884`: approval is checked before manifest/provider work; if generated segments exist and `approval.tts is None`, synthesis fails with CLI guidance currently mentioning only `--engine sapi --voice <voice>` or `--provider module:attribute`. | Update this message to mention `--engine sherpa --voice <sid>` as well. |
| Lazy provider creation | `vouchreel/narration.py:996-998` builds the provider only when at least one segment is pending; all-cached or all-uploaded runs never load the engine. `vouchreel/narration.py:1000-1011` stages per step and commits to `narration/step-XX/<segment.id>-<synthesis_key[:12]><suffix>`. | Existing atomicity, cache reuse and “uploaded audio works without TTS installed” guarantees carry over unchanged. |

### 1.3 CLI, doctor, packaging and existing tests

| Area | Verified facts (file and lines) | Consequence for AN-5 |
|---|---|---|
| CLI TTS parser | `vouchreel/cli.py:747-801` (`_parse_cli_tts`) parses repeatable `--option key=value`, defaults engine to `provider` when `--provider` is passed, requires `--voice` for `sapi`, forbids combining `--provider` with `--engine sapi`, and reports `supported engines: sapi, provider` at line 791. | Add `--engine sherpa` and a first-class `--model-dir` option (or supported option alias) with conflict checks; update parser errors and help text at `vouchreel/cli.py:804-868`. |
| Doctor wiring | `vouchreel/cli.py:409-432`: CLI `doctor` loads the project, calls `run_checks(config)` without `project_path`, then extends with `tts_diagnostics(project)`. `vouchreel/doctor.py:561-569` only calls `tts_diagnostics` inside `run_checks` when `project_path` is supplied, so no duplicate is currently produced. | Preserve this call structure; extend `tts_diagnostics` itself rather than adding a second CLI-side call. |
| SAPI diagnostics | `vouchreel/doctor.py:452-558` reads `narration/script.yaml` and `narration/approval.json` inside broad `try/except`, detects `needs_tts` and `configured_voice`, returns only `WARNING`/`PASS`, checks platform/import/voices/approved voice, and never emits `FAIL`. Existing tests assert these exact names/messages and single-diagnostic results (`tests/test_narration_synthesis.py:1882-2007`). | Keep existing SAPI behavior and names unchanged; dispatch to a new sherpa diagnostic only when the approval engine is `sherpa`, so current tests and projects are unaffected. |
| Packaging extras | `pyproject.toml:22-27`: base dependencies are `playwright>=1.49`, `pydantic>=2`, `PyYAML>=6`, `typer>=0.12`, `Pillow>=10`; extras are `ffmpeg`, `tts-sapi = ["pyttsx3>=2.99,<3"]`, `test`. Packaging data at `pyproject.toml:39-49` includes only example YAML/HTML; no model assets. | Add `tts-sherpa = ["sherpa-onnx>=2.0.4,<3"]`; leave base dependencies and package data untouched. |
| Packaging test | `tests/test_packaging.py:56-73` asserts exact equality of `project["optional-dependencies"]`, including `tts-sapi` and `test`. | Must be updated in the same slice that adds `tts-sherpa`; otherwise the base test suite fails. |
| Optional smoke-test pattern | `tests/test_tts_sapi_smoke.py:1-54` skips off Windows or when `pyttsx3` is missing, never downloads models or uses the network, and exercises real synthesis plus probe and missing-voice no-fallback behavior. | Mirror this with `tests/test_tts_sherpa_smoke.py` gated on the extra + an explicit model-directory environment variable; never required for base CI. |
| Local environment | [Verified] Local `.venv`: Python 3.12.7, pytest 9.2.0, `pyttsx3` 2.99; `sherpa-onnx` is not installed in the project venv. | Base tests must pass without `sherpa-onnx`; the new smoke test must skip cleanly in this environment. |

---

## 2. Proposed module boundaries and integration points

### 2.1 New adapter module: `vouchreel/tts_sherpa.py`

[Proposed] Keep `vouchreel/tts.py` focused on SAPI and create `vouchreel/tts_sherpa.py`, mirrored on the SAPI adapter’s structure:

| Symbol | Responsibility |
|---|---|
| `SHERPA_ENGINE = "sherpa"`, `SHERPA_INSTALL_HINT` | Engine identifier and `python -m pip install "vouchreel[tts-sherpa]"` remediation text. |
| `SherpaTtsError(RuntimeError)` | All adapter failures (missing dependency, invalid options, missing/corrupt model assets, engine construction, synthesis, invalid output). |
| `_SHERPA_ALLOWED_OPTIONS = frozenset({"model_dir", "model", "lexicon", "rule_fsts", "speed"})` | Closed set so typos cannot silently change voice/model behaviour. |
| `validate_sherpa_options(options: dict[str, Any] | None) -> dict[str, Any]` | Pure, dependency-free validation of option presence/types/ranges and relative-asset safety. Used by `TtsConfig.validate_configuration`, CLI error reporting, and doctor. |
| `resolve_sherpa_model_files(options, project_dir: Path) -> ResolvedSherpaFiles` | Resolves `model_dir` (absolute or project-relative), `model`, comma-separated `lexicon` and optional `rule_fsts` to existing non-empty files; rejects absolute paths or `..` traversal in inner filenames; does not load native libraries. Shared with doctor/readiness checks. |
| `_load_sherpa()` | Lazy `import sherpa_onnx`; maps `ImportError` to `SherpaTtsError` including `SHERPA_INSTALL_HINT`. No network access. |
| `SherpaKokoroTtsProvider` | Implements `NarrationProvider`. Constructor validates settings, resolves files, imports sherpa, builds configs, validates them, constructs `OfflineTts`, checks speaker range. `synthesize(text, directory)` generates, writes WAV, probes, and cleans up partial files. Accepts an internal testing seam (e.g. `sherpa_loader`/factory) analogous to SAPI’s `engine_factory`. |
| `preflight_sherpa(...)` | Optional helper used by doctor for dependency/files readiness without constructing the native engine or importing `sherpa_onnx`. |

Module-level import rules:

- Importing `vouchreel.tts_sherpa` must only require the standard library plus `vouchreel.audio_probe`; `sherpa_onnx` is imported only inside `_load_sherpa()`.
- No module-level model paths, downloads, environment downloads, or global engine instances.

### 2.2 Changes to existing modules

| File | [Proposed] change |
|---|---|
| `vouchreel/interfaces.py` | No change. Preserve `NarrationProvider.synthesize(text, directory) -> Path` verbatim. |
| `vouchreel/narration_script.py` | Extend `TtsConfig.engine` to `Literal["sapi", "sherpa", "provider"]`; add `sherpa` validation branch in `validate_configuration` (reject `provider_spec`, require explicit numeric `voice`, call `validate_sherpa_options`); keep `tts_settings_sha256` canonical payload unchanged so existing approvals remain valid. |
| `vouchreel/narration.py` | Extend `_build_approved_provider(tts, *, project_dir)` with a `sherpa` branch that resolves relative model paths against `project_dir`, constructs `SherpaKokoroTtsProvider`, maps `SherpaTtsError` to a clear `NarrationError` (no fallback). Update the guidance string at lines 879-884 to mention `--engine sherpa`. Staging, cache and manifest logic stay unchanged. |
| `vouchreel/cli.py` | Extend `_parse_cli_tts` with `engine == "sherpa"` and an explicit `--model-dir` option on `narration approve` (mapped into `options["model_dir"]` with conflict detection against `--option model_dir=...`), update help text and error messages (`--engine`, `--voice`, `--model-dir`, `--option`), and keep `--provider` semantics unchanged. |
| `vouchreel/doctor.py` | Turn `tts_diagnostics` into an engine-aware dispatcher: if the loaded approval records `engine == "sherpa"`, return only sherpa readiness diagnostics; otherwise keep the current SAPI diagnostic exactly as-is. `run_checks` keeps its current signature and behavior. |
| `pyproject.toml` | Add `tts-sherpa = ["sherpa-onnx>=2.0.4,<3"]`; no base dependency or package-data change. |
| `tests/test_packaging.py` | Update the exact optional-dependencies assertion; optionally add a guard that package data contains no model artifacts (`*.onnx`, `voices.bin`, `tokens.txt`, `lexicon-*.txt`, `*.fst`). |
| New tests | `tests/test_tts_sherpa.py` (mocked unit tests) and `tests/test_tts_sherpa_smoke.py` (optional skipped acceptance smoke); extend `tests/test_narration_synthesis.py` for config/CLI/doctor/no-fallback integration. |

The generic `provider` engine remains the escape hatch for any third-party implementation, including external Kokoro wrappers, and is not replaced by `sherpa`.

---

## 3. Model and runtime requirements

### 3.1 Verified `sherpa-onnx` runtime facts (2026-12-30)

| Fact | Evidence |
|---|---|
| Package and version | [Verified] PyPI `sherpa-onnx` 2.0.4, Apache-2.0, `requires_python >=3.7`, depends only on `sherpa-onnx-core==2.0.4`. `sherpa-onnx-core` 2.0.4 is `py3-none-win_amd64` for Windows (~17.5 MB wheel) and Apache-2.0; the wrapper `cp312-win_amd64` wheel is ~2.7 MB. |
| Works without numpy/soundfile | [Verified] Installing `sherpa-onnx==2.0.4` + `sherpa-onnx-core==2.0.4` with `--no-deps` into an isolated target and importing worked with no `numpy` installed (`importlib.util.find_spec("numpy") is None`): `sherpa_onnx.version == "2.0.4"`, `sherpa_onnx.onnxruntime_version == "1.28.2"`. Windows wheels bundle `onnxruntime.dll`, `sherpa-onnx-c-api.dll`/`.lib`, `sherpa-onnx-cxx-api.dll`/`.lib`. |
| Python class/field availability | [Verified] `sherpa_onnx.OfflineTts` exposes only `generate`, `sample_rate`, `num_speakers`, and `lang` (no speaker-name enumeration). `OfflineTtsConfig(model, rule_fsts="", rule_fars="", max_num_sentences=1, silence_scale=0.2)` has a Python `.validate()` method. `OfflineTtsModelConfig(..., kokoro=..., num_threads=1, debug=False, provider="cpu")`. |
| Kokoro config signature | [Verified from runtime introspection and upstream `v2.0.4` headers] `OfflineTtsKokoroModelConfig(model, voices, tokens, lexicon="", data_dir="", dict_dir="", length_scale=1.0, lang="")`. `lexicon` accepts comma-separated file paths; source splits on `,` and validates each file exists. |
| Deprecated/ignored fields | [Verified from upstream `v2.0.4` `offline-tts-kokoro-model-config.h/.cc`] `data_dir` is deprecated and ignored since v2.0.0 (espeak-ng no longer used); `lang` is deprecated/ignored with a warning when non-empty; `dict_dir` is unused. `Validate()` requires non-empty existing `model`, `tokens`, `voices`, and any provided lexicon files. |
| Lexicon is required for text generation | [Verified from upstream `v2.0.4` `offline-tts-kokoro-impl.h`] The text-to-token path calls `TokenizeSentence`; when no lexicon was loaded it logs `"No lexicon available. Please provide --kokoro-lexicon."` and returns no tokens, producing no audio. This means models without a lexicon (notably `kokoro-en-v0_19` archives) do not work out of the box on 2.0.4 for text input. |
| Recognition of files read at runtime | [Verified from source] `OfflineTtsKokoroImpl` reads `tokens` (twice), loader reads comma-separated `lexicon` files; `OfflineTtsKokoroModel` reads `model` and `voices`; `OfflineTtsConfig` loads `rule_fsts` via text normalizers. `espeak-ng-data` and `dict/` are not referenced by the v2.0.4 Kokoro text path. |
| Generation API and output | [Verified from `v2.0.4` pybind source] `tts.generate(text, sid=0, speed=1.0, callback=None)` and `tts.generate(text, config: GenerationConfig, callback=None)` exist; returns `GeneratedAudio(samples, sample_rate)`. [Verified locally] `_sherpa_onnx.GeneratedAudio().samples` is a Python `list` of floats and `sherpa_onnx.write_wave(filename, samples, sample_rate)` accepts a plain float sequence and returns `bool`. |
| WAV writer format | [Verified from upstream `v2.0.4` `wave-writer.cc/.h`] `write_wave` writes mono, 16-bit PCM WAV at the supplied sample rate, clamping float samples `[-1, 1]` to int16. No `soundfile`/`numpy` dependency is needed for writing. |
| Sample rate | [Verified from official sherpa-onnx Kokoro docs] Kokoro model sample rate is fixed at 24000 Hz (mono). Adapter should still use the returned `audio.sample_rate` and reject missing/invalid values rather than hard-coding only. |
| Silent speaker fallback inside native code | [Verified from `v2.0.4` `offline-tts-kokoro-impl.h`] When `sid >= num_speakers` or `sid < 0`, the C++ implementation logs an error and sets `sid = 0` instead of failing. | Vouchreel must validate `0 <= sid < tts.num_speakers` in Python before every synthesis and fail with a clear error; never rely on native clamping. |
| Native failure behaviour risk | [Verified from source inspection] `OfflineTtsConfig.validate()` checks existence of model/tokens/voices/lexicon, but construction (`OfflineTts(config)`) does not call `Validate()` first; missing/corrupt assets can fail deep inside C++/ONNX Runtime (or call error/exit paths). | Preflight all files in Python, call `config.validate()` before constructing `OfflineTts`, wrap construction in exception mapping, and document that corrupt/native assets are outside Vouchreel’s sandbox guarantee. [Assumption] Well-formed official archives load reliably; confirm with smoke test. |

### 3.2 Official Kokoro model archives (verified release metadata)

GitHub release `k2-fsa/sherpa-onnx` tag `tts-models` assets (HTTP HEAD/content-length + release asset SHA-256 digest, verified 2026-12-30):

| Archive | Size (bytes) | SHA-256 digest | Notes |
|---|---|---|---|
| `kokoro-int8-multi-lang-v1_1.tar.bz2` | 147,082,503 | `6ea79a9e7384721688b715d0fd4075a057559ca98e82b17760ead993918c777c` | **Preferred profile**; Chinese + English, 103 speakers per official docs. |
| `kokoro-multi-lang-v1_1.tar.bz2` | 364,828,737 | `6875844c082121da6e448dcb1e7f22f579042589e48611907a7d4913e88bed62` | Full-precision variant (~348 MiB). |
| `kokoro-int8-multi-lang-v1_0.tar.bz2` | 132,371,493 | `986f8279096a8feeba7debbb229c9d878cb52caed46ad53279b2a0557bf121d7` | Chinese + English, 53 speakers; docs show same file layout family. |
| `kokoro-multi-lang-v1_0.tar.bz2` | 349,894,751 | `554078e536e7f426be00f3bda601307dbc26b3baa3607af962abe61fe167c25c` | Full-precision v1.0. |
| `kokoro-int8-en-v0_19.tar.bz2` | 103,248,205 | `c9f0dd393615805b0bab050c340834d5e684e732aec91c0e860cd30e982c08bd` | English-only, 11 speakers; docs list only `model.onnx`, `voices.bin`, `tokens.txt`, `espeak-ng-data`, LICENSE/README — **no lexicon**, so not usable as-is on sherpa-onnx 2.0.4 text path. |
| `kokoro-en-v0_19.tar.bz2` | 319,625,534 | `912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7` | Full-precision v0.19. |

[Verified] Full tar listing of `kokoro-int8-multi-lang-v1_1.tar.bz2` (streamed without keeping the archive) shows root directory `kokoro-int8-multi-lang-v1_1/` containing:

- Required model assets: `model.int8.onnx` (114,261,456 bytes), `voices.bin` (53,790,720 bytes), `tokens.txt` (1,111 bytes), `lexicon-us-en.txt` (5,956,885 bytes), `lexicon-gb-en.txt` (6,366,635 bytes), `lexicon-zh.txt` (2,122,145 bytes).
- Optional Chinese text-normalization FSTs: `number-zh.fst`, `phone-zh.fst`, `date-zh.fst`.
- Documentation/notices: `README.md` (points to `https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh`), `LICENSE` (Apache License 2.0 text, 11,358 bytes).
- Extra unused-at-runtime directories: `espeak-ng-data/` (many espeak-ng data files, including `phondata`, language dicts/voices) and `dict/` (`jieba.dict.utf8`, `idf.utf8`, etc.). These are ignored by sherpa-onnx 2.0.4’s Kokoro path but matter for licensing (§6).

[Verified from official docs page] `kokoro-int8-multi-lang-v1_0` layout includes `model.onnx`/`model.int8.onnx` (depending on variant), `voices.bin`, `tokens.txt`, `lexicon-us-en.txt`, `lexicon-gb-en.txt`, `lexicon-zh.txt`, `number-zh.fst`, `phone-zh.fst`, `date-zh.fst`, `dict/`, `espeak-ng-data/`, `LICENSE`, `README.md`.

### 3.3 Proposed runtime invocation shape

[Proposed] Inside `SherpaKokoroTtsProvider` constructor, after pure validation and file preflight:

```python
kokoro = sherpa_onnx.OfflineTtsKokoroModelConfig(
    model=str(files.model),
    voices=str(files.voices),
    tokens=str(files.tokens),
    lexicon=",".join(str(path) for path in files.lexicons),
    # data_dir, dict_dir, lang intentionally left empty (deprecated/ignored)
)
model_cfg = sherpa_onnx.OfflineTtsModelConfig(
    kokoro=kokoro,
    num_threads=1,
    debug=False,
    provider="cpu",
)
config = sherpa_onnx.OfflineTtsConfig(
    model=model_cfg,
    rule_fsts=",".join(str(path) for path in files.rule_fsts),
)
if not config.validate():
    raise SherpaTtsError("Kokoro model configuration is invalid ...")
tts = sherpa_onnx.OfflineTts(config)
if not (0 <= sid < tts.num_speakers):
    raise SherpaTtsError("approved Kokoro speaker ID ... out of range ...; no fallback voice is used")
```

Synthesis:

```python
audio = tts.generate(text, sid=sid, speed=speed)
# validate audio.samples is non-empty, all values finite, audio.sample_rate > 0
ok = sherpa_onnx.write_wave(str(output), audio.samples, int(audio.sample_rate))
if not ok:
    raise SherpaTtsError("Kokoro did not produce a WAV file")
probe_audio(output)  # existing FFmpeg validation; map AudioProbeError to SherpaTtsError
```

Notes:

- `speed` is the `GenerationConfig.speed` / `generate(..., speed=...)` multiplier (larger is faster). Default 1.0. Do not expose `length_scale` separately in AN-5 to avoid two conflicting speed controls.
- Keep engine construction once per provider instance (one `synthesize_project` run), since loading a ~114 MB model is expensive; `_build_approved_provider` already instantiates once for all pending segments.
- `num_threads` could be exposed later as an option if benchmarks justify it; it is not required for correctness and keeping it fixed at 1 (or a modest constant) makes performance discussion simpler. [Proposed]
- [Assumption] `provider="cpu"` and default execution provider work on Windows CPU-only installs; verify in optional smoke test. CUDA is out of scope.

---

## 4. Configuration and voice selection

### 4.1 Engine identity

[Proposed] Engine name: **`sherpa`** (matching prior M2.10 reconnaissance at `docs/milestones/M2.10_ASSISTED_NARRATION_RECONNAISSANCE.md:243,402,652` and the `tts-sherpa` extra). Alternatives such as `"kokoro"` are rejected for this slice because the runtime adapter is sherpa-onnx-based and the engine identity should describe the execution adapter; a future different runtime could add another explicit engine value rather than silently reinterpreting `"sherpa"`.

### 4.2 `TtsConfig` shape and options

`TtsConfig` fields remain `engine`, `provider_spec`, `voice`, `options`, `settings_sha256`. For `engine == "sherpa"`:

| Field | Rule | Rationale |
|---|---|---|
| `provider_spec` | Must be `None`. | `sherpa` is a built-in engine; `--provider` cannot be combined. |
| `voice` | Required, non-empty string representing a non-negative decimal integer speaker ID (`0`, `1`, …; no sign/whitespace; canonicalized as trimmed string; range checked at runtime against `tts.num_speakers`). | Python API exposes `sid`/`num_speakers` only, not speaker names; numeric ID is stable across models and machines. Reject non-integer/negative at approval parse; reject out-of-range before synthesis (no fallback to sid 0). |
| `options.model_dir` | Required non-empty string. Stored exactly as user-supplied after trimming; may be absolute or relative to the project directory (`project.yaml` parent). Resolved at provider construction and doctor time; must be an existing directory containing readable files. | User-supplied model directory is the no-bundling/no-download boundary. Relative paths keep approvals portable within a project tree. |
| `options.model` | Optional relative filename inside `model_dir` (e.g. `model.int8.onnx`). Reject absolute paths, drive letters, and `..` traversal. If omitted, discover exactly one of `model.int8.onnx` or `model.onnx`; if both or neither exist, fail with clear remediation. | Avoids hard-coding full vs int8 filename while refusing ambiguous silent choices. |
| `options.lexicon` | Required non-empty comma-separated list of relative filenames inside `model_dir`, e.g. `lexicon-us-en.txt,lexicon-zh.txt` or `lexicon-gb-en.txt,lexicon-zh.txt`. Each segment must be a safe relative filename, exist and be non-empty. | sherpa-onnx 2.0.4 requires a lexicon for text input; language/pronunciation choice is speech-affecting and must be explicit and hash-bound. |
| `options.rule_fsts` | Optional comma-separated list of relative filenames inside `model_dir`, e.g. `number-zh.fst,date-zh.fst,phone-zh.fst`. Each must be safe, exist and be non-empty. Passed as `OfflineTtsConfig.rule_fsts`. | Optional text normalization for Chinese numbers/dates/phones; not required for English-only narration. |
| `options.speed` | Optional finite number (not bool), `0.5 <= speed <= 2.0`; default `1.0`. | Bound speech-affecting setting; explicit range prevents accidental unusable pacing. |
| Any other option | Rejected by `validate_sherpa_options` with the supported option names listed. | Matches SAPI typo protection (`vouchreel/tts.py:46-52`). |

[Proposed] CLI convenience: add `--model-dir PATH` to `narration approve` for `--engine sherpa`, which writes `options["model_dir"]`; if both `--model-dir` and `--option model_dir=...` are supplied, reject as duplicate. `--model-dir` with `--engine sapi`/`provider` or without `--engine sherpa` is an error. `--engine sherpa` requires `--voice <sid>` and a model directory; `--provider` cannot be combined with it.

Example approval:

```text
vouchreel narration approve project.yaml --engine sherpa --voice 3 \
  --model-dir models/kokoro-int8-multi-lang-v1_1 \
  --option lexicon=lexicon-us-en.txt,lexicon-zh.txt \
  --option speed=1.0
vouchreel narration synthesize project.yaml
```

Chinese text normalization example:

```text
vouchreel narration approve project.yaml --engine sherpa --voice 45 \
  --model-dir models/kokoro-int8-multi-lang-v1_1 \
  --option lexicon=lexicon-us-en.txt,lexicon-zh.txt \
  --option rule_fsts=number-zh.fst,date-zh.fst,phone-zh.fst
```

### 4.3 Approval, cache and compatibility behaviour

- `tts_settings_sha256` (`vouchreel/narration_script.py:176-191`) already hashes `engine`, `provider_spec`, `voice`, and normalized `options`, so `model_dir`, `model`, `lexicon`, `rule_fsts`, `speed`, and speaker ID are all bound. Changing any of them changes `settings_sha256` and requires re-approval / invalidates cache reuse.
- `AudioEntry` records `engine`, `provider_spec`, `voice`, `options`, `settings_sha256`, `text_sha256`, `synthesis_key`, probe metadata (`vouchreel/narration.py:232-247,1050-1067`); cache validation compares all of them (`vouchreel/narration.py:781-820`). No manifest schema change is needed.
- Existing approvals with `sapi` or `provider` are byte-for-byte compatible because the digest payload keys/values are unchanged. `APPROVAL_SCHEMA_VERSION` stays `1`.
- Old Vouchreel versions encountering `approval.json` containing `"engine": "sherpa"` will reject it as an unsupported engine/validation error (strict literal); that is acceptable forward incompatibility, not a migration of existing files.
- All-uploaded scripts remain valid with `tts: null` or an approved sherpa config without loading the engine (`vouchreel/narration.py:996-998`).
- **Cache caveat [Proposed]:** because the hash binds the configured path string and options, not file contents, replacing a model file in place at the same path would not invalidate cached audio. Document that users should change the model path or re-approve/re-synthesize after replacing model files; an optional `model_revision` string or content fingerprint can be added later if needed.

---

## 5. Dependency and packaging strategy

| Item | [Proposed] decision / verified fact |
|---|---|
| Extra | Add `tts-sherpa = ["sherpa-onnx>=2.0.4,<3"]` under `[project.optional-dependencies]` (`pyproject.toml:24-27`). [Verified] `sherpa-onnx` 2.0.4 depends on `sherpa-onnx-core==2.0.4`, so the wrapper+core versions stay matched; `<3` allows compatible 2.x fixes while preventing an unplanned major break. |
| Base install | Base dependencies at `pyproject.toml:22` remain unchanged; no new mandatory dependency; `NarrationProvider`, SAPI and `provider` work unchanged. |
| No model files | No `.onnx`, `voices.bin`, `tokens.txt`, lexicon, FST or `espeak-ng-data` files in the package, wheel, `package-data` (`pyproject.toml:39-49`) or sdist. The user supplies the extracted model directory. |
| No downloads/network | No code path downloads models, checks for updates, contacts Hugging Face/GitHub, or requires API keys. Tests and doctor perform filesystem/dependency checks only. |
| Python/platform support | [Verified] `sherpa-onnx` 2.0.4 supports Python `>=3.7` with cp312 win_amd64 wrapper and `py3-none-win_amd64` core wheels; Linux/macOS wheels also appear in PyPI metadata, so unlike SAPI it can describe as platform-neutral. Vouchreel still lists Windows as its supported OS in `pyproject.toml:16-21`. |
| No extra runtime deps | Do not add `numpy` or `soundfile` to Vouchreel or the extra: [Verified] `sherpa_onnx` imports without numpy, `GeneratedAudio.samples` converts to a Python list here, and `sherpa_onnx.write_wave` accepts a list and writes 16-bit PCM WAV. If a future sherpa release returns an array-like object, `write_wave` pybind conversion (`Sequence[SupportsFloat]`) should be verified in smoke tests before changing handling. |
| Packaging test | Update `tests/test_packaging.py:69-73` to expect exactly `ffmpeg`, `tts-sapi`, `tts-sherpa`, `test`. Add an assertion that package data contains no model artifacts. |
| CLI startup | Core CLI modules must not import `sherpa_onnx`; `vouchreel/tts_sherpa.py` imports it lazily. `doctor` should use `importlib.util.find_spec`/metadata rather than importing native libraries just to check status. |
| Optional smoke | `tests/test_tts_sherpa_smoke.py` skips unless `sherpa_onnx` is installed **and** `VOUCHREEL_SHERPA_MODEL_DIR` points to a real extracted model directory (optionally `VOUCHREEL_SHERPA_VOICE`, `VOUCHREEL_SHERPA_LEXICON`). Never downloads models; default `pytest` remains offline, deterministic, and green without the extra. |

---

## 6. Licensing and distribution

### 6.1 Verified license facts

| Component / artifact | License evidence | Distribution note |
|---|---|---|
| Vouchreel | MIT (`pyproject.toml:10-11`, `LICENSE`). | Unchanged. |
| `sherpa-onnx` 2.0.4 wrapper and `sherpa-onnx-core` | Apache-2.0 (PyPI metadata; upstream repository `LICENSE` is Apache-2.0). | Installed by pip from PyPI as an optional user action; Vouchreel does not vendor or mirror wheels. Windows core wheel bundles `onnxruntime.dll` and sherpa DLLs. |
| ONNX Runtime | MIT (PyPI metadata for `onnxruntime` 1.32.0). | Bundled inside `sherpa-onnx-core` wheel; Apache-2.0/MIT notice obligations belong to the wheel publisher, not to Vouchreel’s MIT wheel. If Vouchreel ever redistributes a bundle, collect notices first. |
| Kokoro-82M and Kokoro-82M-v1.1-zh models | Apache-2.0 model cards on Hugging Face (verified via GitHub/HF metadata); model archive root `LICENSE` file is Apache 2.0 text (11,358 bytes, verified from `kokoro-int8-multi-lang-v1_1.tar.bz2`). | Vouchreel does not bundle or mirror. Document provenance and that users are responsible for downloading/extracting from official releases. |
| Misaki; pypinyin | Apache-2.0 (GitHub repo metadata for `hexgrad/misaki`); MIT (PyPI metadata for `pypinyin` 0.56.0). | Relevant because sherpa-onnx’s lexicon generation scripts consume Misaki/pypinyin-derived data. Sherpa-onnx lexicon generator scripts are in the Apache-2.0 repo; model archives include generated lexicon files. |
| eSpeak NG | GPL-3.0 (upstream repository metadata). | [Verified] v1.1 int8 archive still contains an `espeak-ng-data/` directory even though sherpa-onnx 2.0.4 ignores `data_dir` and no longer uses espeak-ng at runtime. Redistribution of the **entire archive** by Vouchreel could raise GPL/notice questions; Vouchreel therefore must not redistribute or mirror archives. |
| `dict/` (Chinese segmentation dictionaries) and FSTs | `dict/` contents include `jieba.dict.utf8`, `idf.utf8`, HMM/pos-dict files; FSTs are `number-zh.fst`, `phone-zh.fst`, `date-zh.fst`. Their individual upstream licenses/notices were **not** verified inside this reconnaissance. | Mark as a licensing review item before any redistribution or bundling; runtime does not read `dict/` in 2.0.4. Documentation should disclose archive contents and direct users to review the archive’s own `LICENSE`/`README.md`. |
| `numpy` (not required) | Multi-license expression `BSD-3-Clause AND 0BSD AND MIT AND CC0-1.0` (PyPI 2.6.0 metadata). | Not declared or required by Vouchreel; not needed for the adapter. |

### 6.2 Proposed distribution stance

- **Nothing from the model archives ships in Vouchreel.** No embedding, caching, mirroring, or automatic retrieval of `sherpa-onnx` model archives or extracted assets.
- Documentation (AN-5/AN-6) should record the official release URL (`https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models`), archive names/sizes/SHA-256 digests from §3.2 so users can verify downloads independently, and note that archives contain Apache-2.0 root license plus `espeak-ng-data/` and `dict/` whose third-party notices should be reviewed.
- Vouchreel does not need to change its own MIT license or add model notices to the wheel because it neither bundles nor distributes model files or the sherpa wheel. If a future opt-in download/install command or Vouchreel-hosted mirror is proposed, a separate legal/notice review is required before implementation.
- Do not claim that "Kokoro/sherpa is fully Apache-2.0" without the archive-contents caveat: the root model license and runtime are Apache-2.0, but bundled espeak-ng data and dictionary files must be audited by whoever redistributes an archive.

---

## 7. Diagnostics design

### 7.1 Current behaviour to preserve

`vouchreel/doctor.py:452-558` currently assumes SAPI:
- detects `needs_tts` from `narration/script.yaml` and `configured_voice` from `narration/approval.json` only when `approval.tts.engine == "sapi"`;
- returns a single `WARNING` on non-Windows, on missing `pyttsx3`, on no installed voices, or on a missing approved voice;
- returns `PASS` when voices are available and the approved voice matches;
- never returns `FAIL` and swallows broken sidecars intentionally;
- existing tests assert exact diagnostic count, names (`"Optional SAPI5 TTS"`), statuses, and text (`tests/test_narration_synthesis.py:1882-2007`).

### 7.2 Proposed engine-aware diagnostics

[Proposed] Keep `tts_diagnostics(project_path)` public signature and all SAPI behavior unchanged, but branch on the approved engine discovered from `approval.json`:

1. Parse sidecars inside the existing broad `try/except` (broken files are ignored). Record `approval_tts_engine = approval.tts.engine if approval.tts else None`, plus `script_needs_tts = any(not segment.uploaded_audio ...)`.
2. If `approval_tts_engine == "sherpa"`, run **sherpa readiness checks** and return a list containing only the sherpa diagnostic(s). Do not emit the SAPI warning/PASS for that project (a Kokoro project on non-Windows should not be told SAPI is unavailable).
3. Otherwise (no approval, `sapi`, or legacy/provider), run the existing SAPI logic byte-for-byte so existing tests and behavior remain valid. (If `provider` approval exists, the current SAPI check remains harmless; a `provider`-specific diagnostic is out of scope.)
4. `vouchreel/cli.py:424-425` continues to call `run_checks(config)` then `tts_diagnostics(project)` once; `run_checks(project, project_path=...)` behavior remains unchanged.

### 7.3 Sherpa readiness checks (always `WARNING`/`PASS`, never `FAIL`)

| Check | Implementation | Message/remediation |
|---|---|---|
| Options parse | Call pure `validate_sherpa_options(approval.tts.options)`; catch errors. | `WARNING` with the parse error and `re-approve with valid --engine sherpa settings`; include `SHERPA_INSTALL_HINT` where dependency-related. |
| Dependency present | `importlib.util.find_spec("sherpa_onnx")` (no import of native libs) or `importlib.metadata.version("sherpa-onnx")` if available. | Missing: `WARNING`, remediation `python -m pip install "vouchreel[tts-sherpa]"` (sherpa-onnx>=2.0.4,<3) and note model files are separate. |
| Model directory and files | Resolve options against the project directory using shared `resolve_sherpa_model_files`; check directory exists, selected `model` (or exactly one of `model.int8.onnx`/`model.onnx`), `voices.bin`, `tokens.txt`, each configured lexicon file, and each configured FST; check non-empty size. | `WARNING` listing the missing/ambiguous/empty asset(s), remediation: extract the official Kokoro archive and point `model_dir`/`model`/`lexicon` at it. Do not print stack traces or attempt network access. |
| Speaker ID syntax | Already enforced by pure options/config validation (numeric non-negative); out-of-range against `num_speakers` requires loading model, so leave to provider/synthesis-time failure with clear message (or add optional model metadata read later). | `WARNING` for invalid syntax; synthesis fails fast for out-of-range. |
| Ready | Dependency and all required files present. | `PASS` with resolved model file, lexicon count, speaker ID, and context sentence (`"Required for the current generated-narration workflow."` vs `"Not required ..."`), analogous to current SAPI context. Do **not** construct `OfflineTts` in doctor (avoid model load cost and native failure risk). |

Additional invariants:
- Diagnostics never affect `doctor` exit code unless some unrelated required check fails; warnings keep exit code 0 (`tests/test_narration_synthesis.py:1975-2007` pattern).
- Diagnostic name: [Proposed] `"Optional Kokoro (sherpa-onnx) TTS"`.
- No sherpa import in doctor; all shared preflight helpers live in `tts_sherpa.py` and only use stdlib.
- All-uploaded projects with a sherpa approval (if one was ever recorded) still only warn if configured engine is unavailable? Mirror SAPI nuance: current SAPI doctor still reports engine status even if not needed, with context note; keep analogous behavior.
- Broken script/approval sidecars remain swallowed silently.

---

## 8. Test strategy

All default tests must run offline and deterministically without `sherpa-onnx`, model files, network access, or downloads. Prefer fake sherpa modules/factories and pure stdlib WAV creation.

### 8.1 New unit tests (`tests/test_tts_sherpa.py` or split by concern)

1. **Option validation**
   - Missing/invalid `model_dir` (empty, non-string, bool) rejected.
   - Missing `lexicon` rejected; empty list segments rejected; absolute paths and `..` traversal rejected for `model`, each lexicon entry, each FST entry; unknown options rejected with supported list.
   - `speed` accepts inclusive bounds 0.5/2.0 and default 1.0; rejects bool, NaN/inf, out-of-range, string.
   - `validate_sherpa_options` does not import `sherpa_onnx`.
2. **Model file resolution**
   - `model_dir` absolute and relative to project dir both work; `model` explicit works; omitted `model` picks `model.int8.onnx` or `model.onnx` when exactly one exists and errors when both/neither exist.
   - Missing/empty `voices.bin`, `tokens.txt`, lexicon, FST produce actionable `SherpaTtsError` naming the file.
3. **Adapter with fake sherpa module / injected factory**
   - Missing `sherpa_onnx` import raises `SherpaTtsError` containing `vouchreel[tts-sherpa]`; no fallback.
   - Fake `OfflineTts` construction path: correct `OfflineTtsKokoroModelConfig`/`OfflineTtsModelConfig`/`OfflineTtsConfig` arguments; `data_dir`/`lang`/`dict_dir` not set; `validate()` false raises; `OfflineTts` constructor exception maps to `SherpaTtsError`.
   - Voice ID validation: accepts `0..num_speakers-1`; rejects negative/non-numeric at config parse and `sid >= num_speakers` at provider init/synthesis; asserts no call to `generate` with clamped sid (guards against native silent fallback to 0).
   - `synthesize`: empty/whitespace text fails; creates destination directory; fake `generate` returns floats list `[0.0, 0.25, -0.25, ...]` and fake `write_wave` (or real `sherpa_onnx.write_wave` if installed, but default tests use a fake writing valid WAV via stdlib `wave`) yields non-empty WAV that passes `probe_audio`; returned path is a `Path` inside destination named `sherpa-<uuid>.wav`.
   - Bad output paths: empty samples, non-finite values, zero/negative sample rate, `write_wave` returning `False`, generate exception, file missing/empty → `SherpaTtsError` and no leftover WAV (cleanup tested).
   - `isinstance(provider, NarrationProvider)` is true for the real adapter class (protocol runtime check works with mocked loader/seam).
4. **Configuration and approval integration** (`tests/test_narration_synthesis.py` extensions)
   - `create_tts_config(engine="sherpa", voice="3", options={"model_dir": ..., "lexicon": ...})` produces expected `engine`, `options`, and stable `settings_sha256`; changing each of `voice`, `options.model_dir`, `model`, `lexicon`, `rule_fsts`, `speed` changes the digest.
   - Invalid configurations rejected: `provider_spec` present, missing voice, non-numeric/negative voice, invalid/unknown options, missing `model_dir`/`lexicon`.
   - Existing SAPI/provider config and digest expectations remain unchanged (regression check at `tests/test_narration_synthesis.py:239-290`).
   - Approval round-trip: `approve_script` with sherpa config writes/loads strict approval; tampering with options breaks `settings_sha256`.
5. **Synthesis orchestration integration**
   - `_build_approved_provider` dispatches `sherpa` with resolved project-relative model dir; maps errors to `NarrationError`; missing dependency/model fails approved synthesis with no project YAML/manifest/staging modifications and no fallback to SAPI/provider (mirror `tests/test_narration_synthesis.py:1839-1874`).
   - With fake sherpa provider monkeypatched (analogous to SAPI tests around line 1019), `synthesize_project` generates/caches/reuses clips, records `engine="sherpa"` and options in `narration/audio.json` and updates `Action.narration`; cache invalidation on changed voice/option; all-cached/all-uploaded paths do not construct provider.
   - Existing SAPI/legacy/provider tests remain green.
6. **CLI parsing and help**
   - `narration approve --engine sherpa --voice 3 --model-dir models/kokoro ... --option lexicon=...` writes approval and prints the sherpa settings; `--engine sherpa --option lexicon=...` without `--model-dir` fails clearly; `--model-dir` conflicts with `--option model_dir=...`, with `--provider`, and with other engines; `--engine sherpa` without `--voice` fails.
   - Unsupported-engine error lists `sapi, sherpa, provider`; help text mentions `sherpa`, numeric voice, and model directory.
7. **Doctor tests**
   - Existing SAPI tests (`tests/test_narration_synthesis.py:1882-2007`) pass unchanged: no approval/`sapi` approval still yields exactly the same SAPI diagnostic(s).
   - Sherpa approval + missing `sherpa_onnx`: one `WARNING` named `"Optional Kokoro (sherpa-onnx) TTS"` mentioning `vouchreel[tts-sherpa]`, no SAPI text.
   - Sherpa approval + missing dependency mocked present + missing/empty model dir, missing `voices.bin`/`tokens.txt`/lexicon/FST, ambiguous model files: `WARNING` with actionable file names; no exception; exit code 0 in CLI.
   - Sherpa approval + fake `find_spec` present + temp model dir with required fake assets: `PASS`; no `sherpa_onnx` import attempted (assert via monkeypatched import or module absence).
   - Broken `approval.json`/`script.yaml` swallowed as before.
8. **Packaging tests** (`tests/test_packaging.py`)
   - Update exact optional-dependencies dict at lines 69-73 to include `"tts-sherpa": ["sherpa-onnx>=2.0.4,<3"]`.
   - Base `dependencies` assertion unchanged; assert package-data/package list contains no model file suffixes or `models/` directory.

### 8.2 Optional real smoke test (`tests/test_tts_sherpa_smoke.py`)

Mirror `tests/test_tts_sapi_smoke.py`:

- Skip unless `sys.platform == "win32"` [Assumed target for acceptance, though adapter code is cross-platform], `importlib.util.find_spec("sherpa_onnx")` is present, and `VOUCHREEL_SHERPA_MODEL_DIR` is set to an existing directory (optionally `VOUCHREEL_SHERPA_MODEL`, `VOUCHREEL_SHERPA_LEXICON`, `VOUCHREEL_SHERPA_VOICE`); if not configured, skip with instructions. Never download.
- **Ready path:** construct provider with explicit sid/lexicon, synthesize a short English sentence, assert returned file is in `tmp_path`, size > 0, `probe_audio` duration > 0 and codec/sample-rate fields populated.
- **Failure paths:** nonexistent model dir raises `SherpaTtsError` without fallback; out-of-range speaker ID raises without generating; missing lexicon option fails clearly.
- Document as acceptance evidence, not required base CI.

### 8.3 Manual benchmark / listen test (AN-0 gate)

- On a Windows machine with both SAPI and a user-provided v1.1 int8 model, synthesize the same short narration script with comparable settings; record wall-clock generation time (seconds per audio second / RTF), model load time, peak memory, output format/duration, and a short listening check of naturalness/intelligibility/pronunciation/pacing. Record results in AN-5/AN-6 acceptance documentation. Do not select a default engine solely from this recon; AN-0 requires the listen gate.

---

## 9. Proposed implementation slices

All slices are additive; none should change SAPI5 or `provider` behavior. Each slice ends with the full existing test suite plus new tests passing offline.

| Slice | Scope | Files (expected) | Tests / exit criteria |
|---|---|---|---|
| **S1 — Packaging and docs groundwork** | Add `tts-sherpa` extra; update exact packaging test; add no-model-assets packaging guard; add model/installation/licensing notes to docs (optional in same slice or AN-6 handoff). | `pyproject.toml`, `tests/test_packaging.py`, docs. | Packaging tests pass; base install dependency list unchanged; `pip install -e .[tts-sherpa]` in a disposable environment resolves `sherpa-onnx==2.0.4` on Windows/Python 3.12 (manual verification, no code runtime dependency yet). |
| **S2 — Config, validation and CLI surface** | Create pure parts of `vouchreel/tts_sherpa.py` (`validate_sherpa_options`, file-resolution helpers, errors/hints, no native import); extend `TtsConfig`/`validate_configuration` for `engine="sherpa"`; extend `_parse_cli_tts` and `narration approve` (`--engine`, `--voice`, `--model-dir`, `--option`, help/error text); update missing-TTS guidance string. | `vouchreel/tts_sherpa.py`, `vouchreel/narration_script.py`, `vouchreel/cli.py`, `vouchreel/narration.py` (message only). | Unit tests for option/config validation, digest stability/binding, CLI parsing/conflicts/help; SAPI/provider tests unchanged; approval round-trip works without `sherpa_onnx` installed. |
| **S3 — Provider adapter and synthesis wiring** | Add `_load_sherpa`, `SherpaKokoroTtsProvider` with lazy import, config construction/validation, sid range enforcement, generation, `write_wave`, `probe_audio`, cleanup; wire `_build_approved_provider(tts, project_dir)` sherpa branch with relative path resolution and no fallback. | `vouchreel/tts_sherpa.py`, `vouchreel/narration.py`. | Fake-sherpa adapter tests (valid/invalid output, empty text, missing files/dependency, out-of-range sid, cleanup, protocol conformance); integration tests for provider dispatch/no-fallback/atomic failure/cache reuse; no change to staging/cache code. |
| **S4 — Doctor diagnostics** | Extend `tts_diagnostics` with engine dispatcher and warning-only sherpa readiness checks using pure helpers; preserve SAPI diagnostics and `run_checks` signature. | `vouchreel/doctor.py`. | Existing doctor tests unchanged; new sherpa doctor/CLI tests for missing extra, missing/ambiguous/empty model assets, ready PASS, broken sidecars, exit code 0 on warnings. |
| **S5 — Acceptance smoke and documentation** | Add skipped-by-default sherpa smoke test; document install, model download/provenance/digests, approval example, speaker IDs, license caveats, cache note; run offline full suite + optional real Windows smoke + SAPI vs Kokoro benchmark/listen record. | `tests/test_tts_sherpa_smoke.py`, docs (`docs/milestones/...`, README/help if needed), no source behavior changes expected. | Full default pytest passes offline without extra; smoke skipped cleanly without env/model; on configured machine real synthesis probes WAV; acceptance criteria in §10 checked. |

Effort estimate: S1–S4 is a small-to-medium change (roughly one adapter module, three touched modules, focused tests), dominated by test coverage and careful error/no-fallback behavior rather than algorithmic work. S5 includes manual Windows validation.

---

## 10. Acceptance criteria

1. **Contract preservation:** `NarrationProvider.synthesize(text, directory) -> Path` unchanged; sherpa adapter satisfies the runtime protocol; SAPI5 (`sapi`) and `provider` behavior/tests remain unchanged.
2. **Optional installation only:** Base `pip install vouchreel` has no new dependencies and no model files; `vouchreel[tts-sherpa]` installs `sherpa-onnx>=2.0.4,<3` with matching core; no `numpy`/`soundfile` requirement added.
3. **Explicit selection and no fallback:** `narration approve --engine sherpa --voice <sid> --model-dir <dir> --option lexicon=...` records a strict approval with engine/voice/options hash-bound. Missing dependency, invalid options, missing/ambiguous/empty model files, construction failure, invalid speaker ID, or failed write/probe raises a clear error with zero project YAML/manifest/staging changes; no automatic SAPI/provider or speaker-0 fallback.
4. **User-supplied models only:** Model directory and lexicon/FST paths are resolved locally (project-relative or absolute); no network access, no automatic downloads, no bundled model data in wheel/sdist/package data.
5. **Synthesis result:** `narration synthesize` generates valid mono WAV per segment via sherpa-onnx, validated by `probe_audio` (positive duration, decodable, codec/sample-rate/channels recorded in `narration/audio.json`), commits atomically, reuses cache, and updates `Action.narration` like SAPI output. All-uploaded/all-cached projects do not import or load sherpa.
6. **Approval/cache integrity:** Changing `engine`, `voice`, `options.model_dir`, `model`, `lexicon`, `rule_fsts`, or `speed` changes `settings_sha256`/synthesis key and triggers re-approval/new synthesis; old SAPI/provider approvals continue to load and verify unchanged.
7. **Diagnostics:** `vouchreel doctor` (and `tts_diagnostics`) reports sherpa readiness as `PASS`/`WARNING` only, never `FAIL`, never imports native libraries, names specific missing assets/dependency with install hints, and leaves existing SAPI diagnostics/tests unchanged.
8. **Tests:** Default `pytest` passes offline and deterministically without `sherpa-onnx` or model files; packaging tests assert the new extra and absence of model assets; new unit tests cover validation, fake provider synthesis, cleanup, no-fallback, cache/approval binding, CLI and doctor; optional smoke test skips cleanly when unconfigured and performs real synthesis when configured with no downloads.
9. **Licensing/documentation:** Docs describe official archive provenance, sizes/SHA-256 digests, Apache-2.0 runtime/model root license, presence of `espeak-ng-data/`/`dict/` in archives and the need to review their notices, no Vouchreel bundling/mirroring, and the model-replacement/cache caveat.
10. **AN-0 benchmark gate:** Manual SAPI5 vs Kokoro int8 listen/benchmark note recorded (or explicitly flagged pending) before any decision to promote Kokoro as default; this slice does not silently change the default engine.

---

## 11. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Invalid/corrupt model files trigger native C++/ONNX Runtime errors (possibly process-level failure inside `OfflineTts`) | Poor failure UX, potential crash during synthesis | Pure Python preflight in `validate_sherpa_options`/`resolve_sherpa_model_files` (existence, non-empty, safe relative paths) + `OfflineTtsConfig.validate()` before `OfflineTts(config)`; map all Python exceptions to `SherpaTtsError`; test failure paths with fakes; document native-asset trust boundary; validate real archive in optional smoke. |
| Native silent speaker fallback (`sid` out of range → `sid = 0`) | Wrong voice silently used despite approval | Validate `sid` is a non-negative integer at config parse and `sid < tts.num_speakers` after engine construction; fail with clear `NarrationError`; unit test asserts out-of-range never calls `generate`. |
| `kokoro-en-v0_19` archives lack lexicon and fail on sherpa-onnx 2.0.4 text path | Users copy old advice, get empty/failed audio | Document v1.1 int8 (or v1.0) multi-lang archive with lexicon as the supported profile; require explicit `lexicon` option; remove/adjust earlier recon wording that implies v0.19 works out of the box; error message tells users to supply lexicon files from a v1.x archive. |
| Model footprint, load time and memory (147 MB archive; ~114 MB int8 model + 54 MB voices) | Slow synthesis / memory pressure | Load engine once per provider/run (`_build_approved_provider` already built once for pending segments); no model loading for all-uploaded/all-cached; document disk/RAM expectations; allow future `num_threads` tuning only with benchmarks; no model bundling. |
| Licensing of archive extras (`espeak-ng-data` GPL-3.0; `dict/` unverified) | Redistribution compliance risk | Vouchreel never bundles/downloads/mirrors archives; docs disclose archive contents and root Apache-2.0 license; flag `dict/` and espeak notices for review before any future redistribution/mirroring; optionally document extracting only required files and not committing models to Vouchreel repos. |
| `sherpa-onnx` wrapper/core version mismatch or API drift | Import/attribute failures | Pin `sherpa-onnx>=2.0.4,<3` (wrapper pins exact core); lazy import with clear install hint; test with exact 2.0.4 in S1/S5; keep adapter code small against documented API; verify `write_wave`/`generate` signatures in smoke test. |
| Model files replaced in place at same path do not invalidate cache | Stale cached audio with old model bytes | Document path/re-approval requirement; optionally add a `model_revision` option or content fingerprint later; `engine`/`options` still bind path/filenames/lexicon/speed. |
| Platform/path portability (Windows drive paths, spaces/unicode, relative project dirs) | File resolution failures or approvals tied to machine paths | Resolve `model_dir` relative to project directory at synthesis/doctor time; use absolute resolved paths for sherpa APIs; reject traversal for inner filenames; test relative/absolute and path-with-spaces cases; document that absolute `model_dir` reduces portability. |
| FFmpeg unavailable or probe rejects WAV | Synthesis fails despite model working | Reuse existing `probe_audio` and FFmpeg prerequisites consistently with SAPI; adapter cleans partial WAV; tests use existing FFmpeg-backed probe conventions and mock where appropriate; doctor already reports FFmpeg separately. |
| Extra dependency accidentally imported by base CLI/tests | Breaks zero-extra installs | Lazy import only inside provider loader; module-level stdlib-only shared helpers; doctor uses `find_spec`; packaging/integration tests run without `sherpa_onnx` installed (local venv confirms it is absent). |
| Existing diagnostics/tests regress | Breaks SAPI behavior and test suite | Keep SAPI diagnostic branch text/name/order exactly; dispatch to sherpa only when approval engine is `sherpa`; run existing doctor tests unchanged. |
| Non-deterministic/native CPU results or slight duration drift | Cache comparisons or tests brittle | Existing cache probe duration tolerance is 0.01 s (`vouchreel/narration.py:818`); default unit tests use fakes, not real inference; optional smoke asserts only positive/decodable duration; document no bit-identical guarantee across runtime/hardware versions. |

---

## Open items to confirm before implementation

1. **Engine name and CLI surface:** confirm `sherpa` as the engine value and `--model-dir` as dedicated CLI sugar for `options["model_dir"]` (vs requiring `--option model_dir=...` only).
2. **Supported model profile:** confirm recommending `kokoro-int8-multi-lang-v1_1` (103 speakers) as primary, with `v1_0` layout compatible; document that `v0_19` lacks lexicon and is not supported as-is on sherpa-onnx 2.0.4.
3. **Voice identity:** confirm numeric speaker ID (`--voice <sid>`) rather than attempting speaker names, since the Python API exposes no name enumeration; document where users find speaker IDs in official sherpa-onnx docs.
4. **Explicit lexicon requirement:** confirm requiring `lexicon` (no auto-discovery/guess) so pronunciation/language choice is explicit and hash-bound; consider an optional convenience default only if owner prefers lower setup friction.
5. **Licensing review:** accept “user-provided, never bundled/mirrored” distribution stance and the documentation caveat about `espeak-ng-data/` and `dict/`; schedule notice review before any future download/mirror feature or packaging of model assets.
6. **Benchmark gate:** confirm whether the manual SAPI vs Kokoro listen/benchmark is required before merging S3/S5 or can be recorded as release-readiness evidence after implementation.
