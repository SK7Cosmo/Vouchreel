# Kokoro + sherpa-onnx narration setup

Vouchreel supports two built-in local narration engines, plus an explicit
third-party provider escape hatch:

- **SAPI5 (`sapi`)** is the default on Windows. It uses voices already installed
  with Windows and requires no model assets.
- **Kokoro + sherpa-onnx (`sherpa`)** is an optional local neural TTS engine.
  It requires the optional `sherpa-onnx` Python dependency and user-managed
  Kokoro model files. It uses no cloud service, API key or network connection.

`vouchreel` never downloads model files, and `pip install` does not install
model files. You obtain and extract a compatible model yourself.

## 1. SAPI5 versus Kokoro + sherpa

| | SAPI5 | Kokoro + sherpa-onnx |
|---|---|---|
| Availability | Default on Windows | Optional extra |
| Runtime | Windows built-in speech synthesis (`pyttsx3` adapter) | Local `sherpa-onnx` runtime |
| Model assets | None | User-managed local files |
| Voice choice | Installed Windows voice name/ID | Explicit numeric speaker ID |
| Lexicon | Not applicable | Required explicit lexicon file(s) |
| Cloud / API key | No | No |

SAPI5 is the simplest choice and remains the default. Kokoro is a local neural
TTS alternative with explicit model, speaker and lexicon configuration. It is
not selected automatically, and a sherpa failure never falls back to SAPI5.

## 2. Why Kokoro is optional

Kokoro requires a separate native dependency and a large user-supplied model
directory. To keep the base installation small, offline and dependency-light,
it is shipped behind the `tts-sherpa` extra. Base installations continue to
work without `sherpa-onnx`, including SAPI5 projects and projects that use
uploaded audio only.

## 3. Install the optional dependency

From an existing Vouchreel environment (you can add this later without
reinstalling the base application):

```powershell
python -m pip install "vouchreel[tts-sherpa]"
```

From a source checkout:

```powershell
python -m pip install -e ".[tts-sherpa]"
```

This installs `sherpa-onnx>=2.0.4,<3`. It does **not** install Kokoro model
files.

## 4. Obtain a compatible Kokoro model

Vouchreel does not host, mirror or download models. Obtain an extracted model
archive from the official `sherpa-onnx` TTS model releases:

- Model releases: <https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models>
- sherpa-onnx project: <https://github.com/k2-fsa/sherpa-onnx>
- Upstream Kokoro models: <https://huggingface.co/hexgrad/Kokoro-82M> and
  <https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh>

The current adapter is validated against the multi-language Kokoro archive
layout, for example `kokoro-int8-multi-lang-v1_1` (and the equivalent
`v1_0` layout). These archives include the required lexicon files.

Compatibility is not universal:

- Supported layouts contain one ONNX model file (`model.int8.onnx` or
  `model.onnx`), `voices.bin`, `tokens.txt`, and one or more readable
  `lexicon-*.txt` files.
- Keep exactly one ONNX model file in the model directory. Having both
  `model.onnx` and `model.int8.onnx` is rejected as ambiguous.
- The English-only `kokoro-int8-en-v0_19` / `kokoro-en-v0_19` archives do not
  include a lexicon and are not usable as-is with this adapter, because
  `sherpa-onnx` 2.0.x requires a lexicon for Kokoro text input.
- Do not assume an arbitrary Kokoro archive is compatible. Inspect its file
  layout first and verify it with `vouchreel doctor` and a short synthesis.

Review the archive's own `LICENSE`, `README.md` and third-party notices before
redistributing or sharing it. Model archive contents can include Apache-2.0
components plus `espeak-ng-data/` and other files with their own licensing
considerations. Vouchreel does not redistribute these assets.

## 5. Extract and organise model files

Extract the archive to a local directory, for example inside your project:

```text
my-project/
  workflow.yaml
  models/
    kokoro-int8-multi-lang-v1_1/
      model.int8.onnx
      voices.bin
      tokens.txt
      lexicon-us-en.txt
      lexicon-gb-en.txt
      lexicon-zh.txt
```

A compatible model directory contains:

- **One ONNX model file:** `model.int8.onnx` or `model.onnx`.
- **`voices.bin`:** Kokoro speaker embeddings.
- **`tokens.txt`:** token table used by the runtime.
- **Explicit lexicon file(s):** for example `lexicon-us-en.txt` and/or
  `lexicon-zh.txt`. At least one readable lexicon is required.

Extra files from the archive (such as `espeak-ng-data/`, `dict/`, `README.md`
or `LICENSE`) are not validated by Vouchreel and are not needed for its current
Kokoro path.

## 6. Configure the model directory

`--model-dir` is required for `--engine sherpa`. A relative path resolves from
the directory containing `project.yaml`; an absolute path is also accepted.

```powershell
vouchreel narration approve my-project\workflow.yaml `
  --engine sherpa `
  --model-dir models/kokoro-int8-multi-lang-v1_1 `
  --speaker-id 3 `
  --lexicon lexicon-us-en.txt
```

## 7. Configure the speaker ID

`--speaker-id` is an explicit non-negative integer. Kokoro does not expose
SAPI-style voice names through this runtime; the numeric ID selects the model
speaker. The valid range depends on the model (for example, multi-language
v1.1 archives expose many speakers; v1.0 archives expose a smaller set).
Vouchreel checks the range when the model is loaded and never silently
substitutes speaker ID 0.

```powershell
--speaker-id 3
```

## 8. Configure the lexicon

Pass one or more lexicon files with repeated `--lexicon` options or a
comma-separated value. Relative lexicon paths resolve inside the model
directory; absolute paths are also accepted. Relative paths may not escape the
model directory.

```powershell
vouchreel narration approve my-project\workflow.yaml `
  --engine sherpa `
  --model-dir models/kokoro-int8-multi-lang-v1_1 `
  --speaker-id 3 `
  --lexicon lexicon-us-en.txt `
  --lexicon lexicon-zh.txt
```

Select the lexicon languages that match the narration text. The approved model
directory, speaker ID and lexicon list are bound into the approval digest and
synthesis cache keys.

## 9. Run doctor

Run the engine-aware diagnostics for the project:

```powershell
vouchreel doctor --project my-project\workflow.yaml
```

Doctor checks, without importing or loading `sherpa-onnx`:

- Whether the optional `sherpa_onnx` module is available.
- Whether the configured model directory exists and is readable.
- Whether the required ONNX model, `voices.bin` and `tokens.txt` are present.
- Whether configured lexicon files are readable.
- Whether a speaker ID is configured.

Doctor does not perform inference and does not claim runtime/model
compatibility is verified. A passing doctor check means the dependency and
configured files were established without loading the model; actual synthesis
still verifies the runtime and speaker range.

For a default SAPI project, doctor also prints an informational notice
describing Kokoro + sherpa-onnx as an optional upgrade. Missing optional
narration assets are warnings/information, not required-check failures.

## 10. Approve and synthesize narration

Approve the script with sherpa settings:

```powershell
vouchreel narration approve my-project\workflow.yaml `
  --engine sherpa `
  --model-dir models/kokoro-int8-multi-lang-v1_1 `
  --speaker-id 3 `
  --lexicon lexicon-us-en.txt
```

Then synthesize the approved narration:

```powershell
vouchreel narration synthesize my-project\workflow.yaml
```

The command reports the engine and configured `Speaker ID`. Generated WAV files
are validated with the same FFmpeg-based audio probe used by the rest of
Vouchreel.

## 11. Troubleshooting

- **`sherpa-onnx` dependency is missing:** install the optional extra with
  `python -m pip install "vouchreel[tts-sherpa]"`.
- **Model directory not found / not a directory:** correct `--model-dir`; paths
  are relative to the project file unless absolute.
- **Missing ONNX model, `voices.bin`, or `tokens.txt`:** extract the complete
  compatible model archive; the model directory must contain `model.int8.onnx`
  or `model.onnx`, plus `voices.bin` and `tokens.txt`.
- **Multiple ONNX model files:** remove one so exactly one remains.
- **Lexicon missing or unreadable:** pass a readable lexicon with `--lexicon`;
  keep relative paths inside the model directory.
- **Lexicon path leaves the model directory:** use a relative path inside the
  directory or an absolute path.
- **Speaker ID out of range:** choose an ID within the selected model's speaker
  count; re-approve because the speaker ID is bound to the approval.
- **A model without a lexicon does not synthesize audio:** use a multi-language
  model archive that includes lexicon files.
- **Changing model/speaker/lexicon settings:** re-run `narration approve`; the
  approval digest and synthesis cache are bound to those settings.

## 12. Switch back to SAPI5

SAPI5 remains available. Re-approve the narration with an installed Windows
SAPI5 voice, then synthesize again:

```powershell
vouchreel narration approve my-project\workflow.yaml `
  --engine sapi `
  --voice "Microsoft Zira Desktop"

vouchreel narration synthesize my-project\workflow.yaml
```

Use a voice reported as installed on the machine; `vouchreel doctor` reports
installed SAPI voices and will warn if the approved voice is unavailable. No
automatic engine fallback is performed in either direction.
