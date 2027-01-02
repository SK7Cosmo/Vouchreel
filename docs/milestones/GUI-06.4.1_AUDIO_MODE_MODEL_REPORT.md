# Vouchreel GUI-06.4.1 — Audio Mode Model & Backward Compatibility Report

**Status:** Implemented (data model + backend semantics only)  
**Milestone:** GUI-06.4.1 (Audio mode model)  
**Branch:** `feature/gui-06-narration-studio`  
**Date:** 2027-01-02  
**Scope:** Optional per-segment audio mode (`generated` / `imported` / `omitted`) on `ScriptSegment`, centralized effective-mode resolution, validation of explicit modes against existing signals, hash/approval freshness participation, YAML round-trip compatibility, and focused tests. No UI, import exposure, or render changes in this slice.

---

## 1. What was implemented

### 1.1 `ScriptSegment.audio_mode`

`vouchreel/narration_script.py` — `ScriptSegment` gains an optional field:

```python
audio_mode: Literal["generated", "imported", "omitted"] | None = None
```

- `None` (absent) means the mode is *derived* from the existing signals.
- The field is additive: legacy `script.yaml` files load unchanged, and `dump_script()` omits `audio_mode` when it is `None`, preserving the legacy YAML shape byte-for-byte.

### 1.2 Centralized effective-mode resolution

New `effective_audio_mode(segment)` resolves the effective mode:

| Segment state | Effective mode |
|---|---|
| `audio_mode is None`, `disposition == "omitted"` | `omitted` |
| `audio_mode is None`, `uploaded_audio` set | `imported` |
| otherwise | `generated` |
| `audio_mode` explicitly set | the explicit value |

### 1.3 Explicit-mode validation

A `model_validator(mode="after")` on `ScriptSegment` rejects contradictory explicit modes:

- `audio_mode="omitted"` requires `disposition="omitted"` and `uploaded_audio=None`.
- `audio_mode="imported"` requires `uploaded_audio` to be set (which in turn requires `provenance.kind == "uploaded_audio"` via the existing checks) and `disposition="required"`.
- `audio_mode="generated"` requires `uploaded_audio=None` and `disposition="required"`.

Existing omission semantics are unchanged (omitted segments must use `status="ready"` and carry no review reasons).

### 1.4 Hash and approval freshness

`script_speech_sha256()` now includes `audio_mode` in each segment entry **only when it is explicitly set** (not `None`). Therefore:

- Legacy scripts (no explicit `audio_mode`) keep their exact script hash, so existing approvals remain valid.
- Setting `audio_mode` explicitly — even to the value the existing signals already imply — changes the script identity, so `check_approval()` reports `stale` until the script is re-approved.

### 1.5 Preserved behaviors

- Engine behavior still derives from `disposition` and `uploaded_audio` (omission exclusion, synthesis eligibility, manifest interpretation are unchanged).
- Omitted segments remain complete (`status="ready"`, no review reasons) and excluded from synthesis.
- Legacy YAML loading and serialization round-trip byte-for-byte when `audio_mode` is absent.

---

## 2. Files changed

| File | Change |
|---|---|
| `vouchreel/narration_script.py` | Added `ScriptSegment.audio_mode`; added audio_mode consistency checks to `validate_segment`; added `effective_audio_mode()`; `_script_document()` omits `audio_mode` when `None`; `script_speech_sha256()` includes `audio_mode` when set |
| `tests/test_narration_audio_mode.py` | New focused tests (see §4) |
| `docs/milestones/GUI-06.4_AUDIO_MANAGEMENT_RECONNAISSANCE.md` | Section 6 updated to document the implemented schema design |

---

## 3. Tests (new: `tests/test_narration_audio_mode.py`)

- `test_effective_audio_mode_infers_legacy_signals` — legacy inference: generated / omitted / imported.
- `test_explicit_audio_modes_are_consistent` — explicit `generated`, `imported`, `omitted` are accepted when consistent.
- `test_contradictory_audio_mode_combinations_are_rejected` — five contradictory combinations raise `ValidationError`.
- `test_legacy_yaml_round_trip_omits_audio_mode` — legacy YAML round-trip has no `audio_mode`; loading yields `audio_mode is None`.
- `test_explicit_audio_mode_survives_round_trip` — explicit `audio_mode: generated` survives dump/load.
- `test_explicit_audio_mode_participates_in_script_speech_hash` — explicit `audio_mode` changes the script speech hash.
- `test_explicit_audio_mode_invalidates_approval` — setting `audio_mode` explicitly on an approved script makes `check_approval()` report `stale`.
- `test_existing_omission_and_inference_behaviour_are_preserved` — omission completeness and legacy inference unchanged.

Regression runs (focused):

- `python -m pytest tests/test_narration_script.py -q` → 43 passed.
- `python -m pytest tests/test_narration_audio_mode.py -q` → 8 passed.

---

## 4. Known limitations

- `import_audio()` does not yet set `audio_mode="imported"`; that wiring is part of the later import exposure slice (GUI-06.4 Phase 3).
- `audio_mode` is declarative; existing engine behavior continues to derive from `disposition`/`uploaded_audio`. Future UI work (GUI-06.4 Phase 2/4) will consume `effective_audio_mode()` and may write explicit modes when the user changes the mode.
- The full Python suite is intentionally not run in this milestone (deferred to final production QA).
