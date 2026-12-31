# Vouchreel GUI-03 — Presentation Editor Implementation Report

**Status:** IMPLEMENTED — frontend/backend verification passing; manual UI inspection pending
**Milestone:** GUI-03 (Presentation Editor)
**Branch:** `presentation_editor_gui` (not merged, not pushed)
**Date:** 2026-12-31

---

## 1. Scope and result

GUI-03 adds a visual Presentation Editor to the project workspace, exposed through the existing **Presentation** section (the former `preview` section). It reuses the GUI-02 project-document foundation (`GET /api/projects/document`, `POST /api/projects/update`, sha-checked atomic saves, unknown-field preservation) and the existing presentation engine. The initial GUI-03 slice changed no backend production code; the later sidecar branding write path and Branding Editor Refinement add only the validated app-service endpoints and font plumbing described below, without changing the CLI, project schema defaults or presentation engine logic.

Editable areas:

- **Storyboard / scene order** — reorder workflow scenes by drag-and-drop (handle) or up/down buttons. Reordering moves the complete raw workflow entry verbatim, including assertions, `observe`, narration, `keyframe`, `scroll_y`, `text`, selector and any unknown keys.
- **Scene presentation** — caption, chapter, pause, zoom, camera transition override (empty = project default), highlight on/off; timed caption cues (text, start, end); annotations (text, placement above/below/left/right, start, optional end, gap offset).
- **Camera framing / motion** — per-scene zoom and transition override plus project-level transition default, easing, camera margin and minimum camera ratio. Framing is computed by the existing renderer at capture/render time; the editor states this rather than previewing it.
- **Project presentation settings** — cursor/click indicator/highlight toggles, cursor duration, transition style, maximum caption lines.
- **Opening and closing cards** — eyebrow, title, subtitle, duration.
- **Branding** — inline or sidecar (`branding: branding.yaml`) name, accent/background/foreground hex colours (text input + colour picker + swatch), font family selection limited to supported renderer families / System Default / a validated uploaded custom font, and an optional custom font file copied into the project's `fonts/` folder. Sidecar edits are written to the sidecar file through a dedicated validated endpoint; the project YAML keeps its sidecar reference unchanged and is not duplicated. Inline branding continues to save into the project document.
- **Audio levels** — background and narration volume. The background audio path is preserved untouched.
- **Validation** — client-side checks mirror `vouchreel/config.py` constraints and block save on errors; backend validation errors are mapped back to scene positions and project fields. Field, scene and summary indicators share one draft state.
- **UX refinement pass (GUI-03.1)** — shared inspector auto-scroll for selecting a scene/step in both editors; shared sticky bottom Save/Revert action bar with saved/dirty/saving/failed states; callouts terminology and guidance over the existing annotation model; editable sidecar branding.
- **Branding Editor Refinement (GUI-03.2)** — real-colour usage help and a live branding preview with contrast warning; supported-family dropdown plus validated native custom-font selection/upload; native-picker audit of other manual file-path inputs.

## 2. Implementation slices

| Slice | Files |
|---|---|
| Draft model, validation, serialization, backend-error mapping | `frontend/src/screens/presentationDraft.ts` (new) |
| Shared inspector scrolling | `frontend/src/screens/inspectorScroll.ts`, `frontend/src/screens/useInspectorScroll.ts` (new) |
| Shared sticky action bar and status logic | `frontend/src/screens/EditorActionBar.tsx`, `frontend/src/screens/editorChrome.ts` (new) |
| Presentation Editor UI | `frontend/src/screens/PresentationEditor.tsx` (new) |
| Sidecar branding write path | `vouchreel/app/projects.py` (`update_branding`), `vouchreel/app/api.py` (`POST /api/projects/branding`), `vouchreel/app/workflow.py` (`brandingSource`, raw `fontFile`) |
| Branding refinement: supported font families and renderer lookup | `vouchreel/fonts.py` (new), `vouchreel/render.py`, `vouchreel/doctor.py` |
| Branding refinement: validated font upload + native dialog | `vouchreel/app/projects.py` (`store_font_file`), `vouchreel/app/persistence.py` (`atomic_write_bytes`), `vouchreel/app/api.py` (`POST /api/projects/branding/font`, `POST /api/dialogs/font`), `vouchreel/app/{runtime,desktop,dialogs}.py` |
| Branding refinement UI: colour help, live preview, font selector/upload, path-input audit | `frontend/src/screens/PresentationEditor.tsx`, `presentationDraft.ts`, `CreateProject.tsx`, `Dashboard.tsx`, `frontend/src/{api,types,styles.css}` |
| Workspace section wiring (reuses `preview` section id, now labelled Presentation Editor) | `frontend/src/screens/Workspace.tsx` |
| App-level unsaved-presentation guard and post-save project refresh | `frontend/src/App.tsx` |
| Editor styling (studio layout, authored-hold timeline, sheet/sidebar, responsive) | `frontend/src/styles.css` |
| Focused draft checks | `frontend/scripts/presentationDraft.checks.ts`, `frontend/scripts/check-presentation-draft.mjs` (new), `frontend/package.json` |
| Backend round-trip/preservation/validation tests | `tests/test_app_presentation.py` (new) |
| Built frontend assets served by the app | `vouchreel/app/static/` (rebuilt) |

### Preservation and serialization design

- Editing works on a draft converted from the effective read model. Saving builds a patch from a **deep clone of raw `source`**: nested mappings merge and lists replace wholesale through the existing `persistence.merge_project_document`.
- Only changed fields are written. Scene entries are reordered and edited from cloned raw entries, so unedited raw fields on moved/edited scenes survive verbatim; untouched scenes are byte-value identical.
- Draft scene identity uses the saved 1-based raw workflow index (`key`), stable across reordering. Cue and annotation ids are stable and not reused after removal.
- Numeric inputs keep raw typed text; invalid text is reported by validation instead of being coerced. Serialization ignores unparseable text (client validation blocks saving first).
- Transition is cleared by writing `transition: null` (uses project default). Annotation end cleared by writing `end: null` (holds until scene end).
- Inline branding is a mapping patch preserving other raw palette keys; sidecar branding changes are serialized separately (`serializeBrandingDraft`) and sent to `POST /api/projects/branding`. The sidecar writer merges only supplied fields onto the raw sidecar mapping, validates the whole project through the existing loader, atomically writes only when values changed, and never rewrites the project YAML reference or duplicates branding values into it.
- `audio.background` stays in the cloned raw mapping when only volumes change; the resolved path is never written back.

### UX refinement details (GUI-03.1)

- **Automatic inspector scrolling (GUI-02 + GUI-03):** shared `useInspectorScroll` hook with two animation frames so the inspector has rendered after the selection state update. Pure `inspectorNeedsScroll` checks the inspector rect against sticky top (92 px) and bottom action-bar (112 px) offsets; it scrolls only when the inspector is under the sticky header, above the viewport, or too close to the bottom bar. Selecting an already-comfortably-visible inspector does not move the page. Click handlers (scene/step rows, timeline tiles, validation links) call the stable `requestScroll`, so re-selecting the same scene works. Editing inspector fields never triggers scrolling.
- **Sticky bottom action bar:** shared `EditorActionBar` in both editors shows Saved / Unsaved changes / Saving… / Save failed, disables Save when clean, invalid or stale, keeps Revert all accessible while dirty, preserves existing atomic save/hash/stale flows, and sits in flow above the workspace bottom padding so the last fields remain reachable. Responsive rules stack/wrap on narrow screens.
- **Callouts / annotations / highlights:** the engine has one element-anchored label model (`Annotation`, rendered with timing windows, placement and offset math) plus separate per-scene and global highlight toggles. The editor presents the existing annotation list as **Callouts** (saved as annotations) with clear distinction from highlights, target-selector context, empty states, and create/edit/delete controls. No duplicate schema or fake coordinates were added; renderer consumption is verified through `annotation_windows`.
- **Sidecar branding:** read model adds `brandingSource` (`kind`, `file`, `sha256`) and raw `fontFile`; the sidecar writer shares the stale-token protection for both project and sidecar hashes, validates before writing, preserves unrelated sidecar fields, and returns the refreshed read model. The CLI loader reads the updated sidecar unchanged.

### Branding Editor Refinement details (GUI-03.2)

- **Actual colour usage help:** each colour input now carries a concise description of where the renderer actually consumes it (verified against `vouchreel/render.py` and `effects.py`):
  - **Accent** — title-card logo block, divider, eyebrow and bottom bar; `Chapter` heading text; capture pointer focus outline, click ripple and highlight.
  - **Background** — title-card canvas; FFmpeg pad/fade colour around cards/video; `Chapter`/`Caption`/`Annotation` outline/background; callout box fill (border style 3).
  - **Foreground** — card brand name, title and subtitle text; `Caption` and `Annotation` text.
- **Live branding preview:** sits directly under the colour controls and updates from the current draft values (including unsaved edits). It shows the configured background, foreground text, accent logo block/divider/eyebrow/bottom bar, the brand name, opening eyebrow/title/subtitle, and the selected font family. It uses real WCAG relative-luminance contrast to show the foreground/background ratio and warns below 4.5:1; low contrast is a warning, not a save blocker. Invalid hex values fall back visually with an explicit note.
- **Supported font dropdown:** `vouchreel/fonts.py` defines the supported families with their regular/bold font files (`Arial`, `Calibri`, `Consolas`, `Courier New`, `Georgia`, `Segoe UI`, `Tahoma`, `Times New Roman`, `Trebuchet MS`, `Verdana`). The renderer looks these files up before its existing fallbacks, the read model exposes the list, and `update_branding` rejects unsupported `font` values. The GUI offers **System Default (Arial)**, the supported families, and **Custom Font…**. An existing project with an unsupported family is displayed loudly as `(not supported)` and warned about, never silently rewritten or accepted as a new choice. System Default maps to the schema default `Arial`.
- **Validated native custom font upload:** selecting **Custom Font…** opens the native font picker (`POST /api/dialogs/font`, `*.ttf *.otf`, with tkinter/pywebview fallbacks). The picked file is sent to `POST /api/projects/branding/font`; the app service checks the extension (`.ttf`/`.otf`), non-empty size (20 MB maximum), reads the bytes and validates that Pillow/FreeType can load the face, then copies it atomically into `<project>/fonts/`. Duplicate source names get `-2`, `-3`, … suffixes and existing copies are never overwritten. The returned reference is always project-relative with forward slashes (e.g. `fonts/MyFont.ttf`), which is what gets saved to `branding.font_file`; no absolute source path is written to YAML. If the picked file is already inside the managed `fonts/` folder it is reused in place. The control shows the selected filename and relative reference, offers Replace / Remove, resets an unsupported legacy family to System Default, and surfaces validation/read errors in the field.
- **Preservation:** font upload itself does not edit YAML; the existing dirty/Save flow writes the relative reference with `update_branding` (sidecar) or the inline project patch. Only changed fields are serialized, so unrelated `branding.yaml` keys and the sidecar reference remain untouched. Existing relative references remain readable by the CLI `load_project`, which resolves them to absolute paths only at runtime.

### File-input audit (GUI-03.2)

| Location | Finding | Action |
|---|---|---|
| Presentation Editor → Branding → custom font | Manual text input for `branding.font_file` (machine path risk) | Replaced with supported-font dropdown + native font picker + validated project-managed copy; no manual path entry |
| Create Project → Parent folder | Editable filesystem path input with a Choose button | Made read-only and selected through the native folder picker; keeps the path display |
| Dashboard → Open existing project → “Enter a path” | Collapsible manual YAML path input | Removed; opening uses the native project/YAML picker. The underlying service still accepts paths for CLI/API compatibility |
| Presentation Editor → Audio → background audio | Read-only configured path display | Left unchanged (display only, not an input) |
| Workflow Editor → URL, selector, caption/text fields | Logical identifiers, URLs and content — not local filesystem paths | Left unchanged |

### Honest limitations (no fabricated preview)

- No rendered-video or frame preview is shown. There is no existing engine endpoint/artifact mechanism that returns a presentation preview during editing, and none was invented. The branding preview is a live HTML/CSS swatch of the configured colours, text roles and font family, not a rendered video frame.
- The live preview uses the browser's installed fonts; a custom uploaded font is validated and used by the real renderer, but the browser preview does not load the font file itself. ASS subtitle styling continues to reference the selected font family name, as before.
- Uploading copies the font into the project immediately; reverting the editor removes the YAML reference but does not delete the copied file from `fonts/`, so another configuration cannot lose a shared copy.
- Zoom/framing, transitions, annotations and branding are validated and explained, but their visual result is produced only by the real render/capture pipeline. The UI says zoom is applied at render against the captured target.
- The timeline strip shows **authored holds only** — opening/closing card durations and per-scene pause — explicitly labelled as authored holds, not measured capture/narration timing. No fake durations, waveforms or media are drawn.
- Keyframe and narration editing remains in the Workflow Editor; the Presentation Editor shows factual read-only flags/counts (keyframe, narration, assertions) for context.

### Backend dependencies for future preview work (not implemented here)

- A preview artifact endpoint (e.g. frame/render preview at a chosen scene/time) would be needed for true in-editor preview.
- Factual per-scene measured timing (capture/narration duration) is not exposed by the current read model; the timeline intentionally avoids claiming it.
- Branding has no logo field in the existing schema, so no logo selection was added. Supported fields are name, palette colours, font family and an optional project-managed custom font file reference.

## 3. Validation and save behavior

- Save sends only the computed patch via the existing update endpoint with the document `sha256`. Empty patch (no map-able changes) resets the draft baseline without writing.
- On success, the returned document becomes the new draft and baseline, so dirty clears; the app refreshes project metadata best-effort.
- Stale-document (`409 stale_document`) pauses saving, preserves the draft, and offers an explicit confirmed reload from disk via the existing open/document calls (same approach as Workflow Editor).
- Local validation errors block saving and list messages linked to the affected scene/field. Backend `invalid_project` errors are mapped to the same locations.
- Single-scene revert restores saved values while keeping current order; revert-all restores the baseline deep copy. Confirmations are required when discarding edits.
- Leaving the workspace or closing the project with unsaved presentation changes prompts a guard alongside the existing workflow dirty guard; `beforeunload` warns while dirty.

## 4. Test commands and exact results

```
cd frontend
npm run check:workflow-draft
→ ALL WORKFLOW DRAFT CHECKS PASSED

npm run check:presentation-draft
→ ALL PRESENTATION DRAFT CHECKS PASSED

npm run build
→ tsc --noEmit clean; vite build OK (46 modules)
  ../vouchreel/app/static/index.html                          0.83 kB
  ../vouchreel/app/static/assets/brand-symbol-Bvjj3PDb.png   62.89 kB
  ../vouchreel/app/static/assets/index-CtBzezJW.css          49.46 kB
  ../vouchreel/app/static/assets/index-IgBjPD8c.js          275.03 kB

python -m pytest tests/test_app_api.py tests/test_app_projects.py
  tests/test_app_persistence.py tests/test_app_jobs.py
  tests/test_app_workflow.py tests/test_app_presentation.py
  tests/test_doctor.py -q
→ 76 passed in 5.61s

python -m pytest -q
→ 869 passed, 2 skipped in 291.51s (0:04:51)
```

The full-suite run completed before the final API success test was added; that test and the final doctor wording edits were verified in the post-change focused run above (`76 passed`), which includes all app-service/API tests and `test_doctor.py`.

`frontend/scripts/workflowDraft.checks.ts` and `frontend/scripts/presentationDraft.checks.ts` now also cover the shared inspector visibility math, status states, save-disabled reasons and branding patch serialization (including sidecar/no-op paths), the supported font list and System Default/Custom/legacy selection mapping, font filename/path checks, relative font references, colour contrast/luminance helpers, low-contrast warnings, unsupported-family warnings and absolute-font-path warnings.

`tests/test_app_presentation.py` covers: read-model presentation fields; scene edits (caption/chapter/pause/zoom/transition/highlight/cues/annotations) persisting and surviving reopening; untouched raw fields (assertions, observe, narration, narration_offset, keyframe, selector, other steps, unrelated project sections) preserved; workflow reorder preserving whole steps; project settings (visuals/audio/opening/closing/branding) persisted, relative audio path preserved, and still readable by the CLI `load_project`; sidecar branding reference and sidecar file preservation; sidecar branding editing without touching project YAML, no-op non-rewrite, invalid branding rejection and stale hash rejection; callout persistence consumed by the annotation timing engine; validation rejections with no write; stale document rejection. Branding refinement tests add: supported-family/renderer candidate checks; valid TTF upload copying validated bytes into `fonts/`, duplicate-safe naming, reuse inside the managed folder, relative `font_file` persistence, inline and sidecar CLI loading; rejection of wrong extensions, corrupt/empty fonts, missing files, unsupported font families, and closed projects (no fonts folder created); sidecar custom font preservation of unrelated fields and untouched project YAML. `tests/test_app_api.py` covers the font dialog callback, upload auth/open-project/type errors and an end-to-end upload → branding save through HTTP.

No new frontend dependencies were added. Backend production changes are limited to the validated sidecar branding write path, supported font metadata/upload/dialog plumbing, renderer font lookup for those families, read-model metadata and doctor message wording.

## 5. Manual UI inspection

Per instruction, no screenshots were captured. The built frontend is served by the app (`vouchreel/app/static`). Open a project, go to **Presentation**, and verify: storyboard reorder, inspector fields, show-settings bento, branding colour controls, validation indicators, Save/Revert, dirty-guard prompts, and persistence after reload.

## 6. Remaining risks / notes

- **File-picker development-launch note:** file-picker behaviour is not currently verified in the direct Python development launch (`python -m vouchreel.app`). Native file-picker functionality must be tested in the packaged Windows application. This is a packaging acceptance requirement, not a reason to introduce development-only workarounds.
- Visual/manual UI inspection is still pending user review.
- Client validation mirrors `config.py`; the backend remains authoritative and maps any drift back into field errors.
- Reorder and edits replace the full `workflow` list in the patch with cloned raw entries; preservation is covered by tests, including unknown top-level keys left out of the patch.
- The `preview` section id was deliberately reused for the Presentation Editor to avoid churn; section labels now read Presentation.

## 7. Recommendation

Proceed to manual UI acceptance for GUI-03 including the Branding Editor Refinement (colour help/live preview, supported font dropdown, native custom-font picker/upload) and path-input audit. All automated frontend draft checks, the production build, the focused app/doctor suite and the full backend test suite pass; changes are uncommitted on `presentation_editor_gui` and have not been pushed.

---

*End of GUI-03 report.*
