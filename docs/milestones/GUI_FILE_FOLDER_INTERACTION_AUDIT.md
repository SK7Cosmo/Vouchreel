# Vouchreel GUI File/Folder Interaction Audit

**Branch:** `render_export_studio`  
**Date:** 2026-01-01  
**Scope:** Investigation only. This report does not implement file/folder fixes or start GUI-06.  
**Related Part A change (separate from this audit):** 16px spacing between the Export Workspace header copy and action row in `frontend/src/styles.css`.

---

## 1. Scope, method and evidence

This audit covers every user-facing file, folder, path, media-file and project-file interaction in the desktop GUI, plus the backend filesystem operations that support them.

**Inspected surfaces**

- Frontend screens/components: `frontend/src/App.tsx`, `screens/Dashboard.tsx`, `screens/CreateProject.tsx`, `screens/Workspace.tsx`, `screens/WorkflowEditor.tsx`, `screens/PresentationEditor.tsx`, `screens/VerificationEditor.tsx`, `screens/ExportWorkspace.tsx`, `frontend/src/api.ts`.
- Desktop shell/dialogs: `vouchreel/app/desktop.py`, `dialogs.py`, `runtime.py`, `__main__.py`.
- Backend services/API: `vouchreel/app/api.py`, `projects.py`, `persistence.py`, `rendering.py`, `verification.py`, `jobs.py`, `workflow.py`, `errors.py`.
- Existing tests and acceptance records: `tests/test_app_api.py`, `test_app_projects.py`, `test_app_persistence.py`, `test_app_presentation.py`, `test_app_render.py`, `tests/test_packaging.py`, `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md` (including L-07, L-09), prior GUI milestone reports, and `docs/architecture.md`.

**Evidence levels used in this report**

- **Verified (code)** — direct inspection of the implementation path.
- **Verified (automated tests exist)** — dedicated tests in the repository cover the backend/API/helper behaviour. This audit inspected those tests; it did not rerun the Python suite. (Frontend checks and production build were run only for Part A.)
- **Untested (runtime)** — no packaged Windows/WebView2 manual execution, no native picker execution, no real `os.startfile`, and no real WebView2 media/download run were performed in this audit.

**Important scope note:** The repository contains no frozen executable or installer definition (no PyInstaller/Inno/NSIS config was found). "Packaged Windows/WebView2" below means the intended installed desktop path launched through `vouchreel-gui` / `python -m vouchreel.app` using `pywebview` with `gui="edgechromium"` (WebView2) and the native dialog callbacks in `desktop.py`. "Browser dev mode" covers `python -m vouchreel.app --browser` (built static app served by the local API) and `--dev` (Vite origin with token in the query string). Both browser modes use the tkinter fallback dialogs.

---

## 2. Runtime modes and the file-access boundary

### 2.1 Three relevant runtime modes

| Mode | How launched | Frontend origin | Dialog provider | Open-folder provider |
|---|---|---|---|---|
| Browser dev — built app | `python -m vouchreel.app --browser` | `http://127.0.0.1:<port>` | `tkinter` fallback (`dialogs.py`) | Server-side `os.startfile` |
| Browser dev — Vite | `python -m vouchreel.app --dev` + `npm run dev` | `http://localhost:5173` | `tkinter` fallback | Server-side `os.startfile` |
| Packaged/desktop Windows shell | `vouchreel-gui` / `python -m vouchreel.app` with `[gui]` | `http://127.0.0.1:<port>` inside WebView2 | `pywebview` `window.create_file_dialog` callbacks | Server-side `os.startfile` |

Relevant code:

- `desktop.py:21-66` creates the pywebview window and injects folder/project/font callbacks calling `window.create_file_dialog(...)` from whatever thread serves the HTTP request.
- `runtime.py:94-107` falls back to `tk_choose_folder`, `tk_choose_project`, `tk_choose_font`.
- `dialogs.py:22-79` wraps each tkinter dialog in `try/except Exception: return None`.
- `desktop.py:40-47` likewise catches every exception in `choose(...)` and returns `None`.
- `api.py:311-316` exposes `POST /api/dialogs/{folder,project,font}`, returning `{"path": <string|null>}`.
- `__main__.py:25-34` puts the token in the URL query string for `--dev`; `api.py` embedded bootstrap token is used for the built app.

### 2.2 Filesystem write/read locations

- Project folder: `workflow.yaml`, optional `branding.yaml` sidecar, `fonts/`, `output/verification/`, `output/render/`.
- User config: `%LOCALAPPDATA%/Vouchreel/recent-projects.json` (or `VOUCHREEL_CONFIG_DIR` / `~/.vouchreel`), `projects.py:55-63`, `101-157`.
- Served static assets: `vouchreel/app/static/` (`api.py:490-548`).
- Temp files: same-directory atomic write temp files and `validate_project_document` temp YAML files, always cleaned on failure (`persistence.py:55-98`, `147-185`).

---

## 3. Interaction inventory

Statuses use only: **WORKING**, **PARTIALLY WORKING**, **BROKEN**, **PLACEHOLDER**, **NOT IMPLEMENTED**, **UNKNOWN**.

"Verified" in the notes means verified by code inspection and/or existing repository tests as specified; native runtime interactions in WebView2/tkinter were not executable in this audit.

### 3.1 Active interactions (24)

| ID | GUI interaction | Frontend → backend path | Browser dev mode | Packaged Windows/WebView2 | Primary classification | Evidence / notes |
|---|---|---|---|---|---|---|
| **GFF-01** | Open project picker (Dashboard hero, sidebar "Open project", "Browse files") | `App.tsx:150-158` → `api.chooseProject()` → `POST /api/dialogs/project` (`api.py:313-314`); packaged `desktop.py:51-57` OPEN_DIALOG; dev `dialogs.py:60-79` | **UNKNOWN** (tkinter fallback from HTTP worker thread, failures silently become `None`) | **UNKNOWN** (pywebview dialog invoked from HTTP request thread; no packaged test; failures swallowed) | **UNKNOWN** | Backend endpoint verified by `test_dialog_endpoints_use_injected_callbacks`; native picker never tested by automation. Picker is file-only, not folder selection (A-01). |
| **GFF-02** | Open selected project YAML/file path | `App.tsx:132-148` → `POST /api/projects/open` (`api.py:305-306`) → `ProjectService.open_project` (`projects.py:228-253`) → `resolve_project_file` (`persistence.py:38-52`) | **WORKING** (backend/API tested; UI wiring code-inspected) | **WORKING** once a path is returned (same backend path) | **WORKING** | `test_project_endpoints_lifecycle`, `test_open_project_from_directory_and_file`, `test_open_project_errors_are_structured`; loads YAML, validates project, remembers in recent. |
| **GFF-03** | Recent projects list load + availability check | `App.tsx:57-64`, `Dashboard.tsx:228-259` → `GET /api/projects/recent` → `ProjectService.recent` (`projects.py:101-130`) | **WORKING** | **WORKING** | **WORKING** | `test_recent_projects_persist_across_service_instances`; `exists` uses `Path.is_file()`, missing entries disabled in UI. |
| **GFF-04** | Open a recent-project row | `Dashboard.tsx:232-255` → `onOpenPath(item.path)` → `App.tsx:132-148` → `/api/projects/open` | **WORKING** | **WORKING** | **WORKING** | Same tested open path; missing rows disabled (`disabled={busy || !item.exists}`). |
| **GFF-05** | Choose parent folder in Create Project | `CreateProject.tsx:46-53` → `api.chooseFolder()` → `POST /api/dialogs/folder`; packaged `desktop.py:50` FOLDER_DIALOG; dev `dialogs.py:22-36` | **UNKNOWN** (tkinter fallback, fails silently if Tk/display unavailable) | **UNKNOWN** (pywebview cross-thread dialog risk; untested) | **UNKNOWN** | Endpoint verified with injected callback only. Parent input is read-only; default `homeDirectory` still allows creating in home if picker fails (`CreateProject.tsx:13-14, 122-138`). |
| **GFF-06** | Live destination preview / project name validation | `CreateProject.tsx:22-44` → `POST /api/projects/preview` → `ProjectService.preview_project_name` / `check_project_name` (`projects.py:163-203`) | **WORKING** | **WORKING** | **WORKING** | `test_preview_reports_destination_and_problems`; checks name rules, reserved Windows names, parent existence/dir, destination existence; no writes. |
| **GFF-07** | Create project folder + starter `workflow.yaml` | `CreateProject.tsx:55-67` → `POST /api/projects/create` → `create_project` (`projects.py:209-226`) → `create_project_file` (`persistence.py:278-310`) | **WORKING** | **WORKING** | **WORKING** | `test_create_project_creates_folder_and_opens_it`, invalid-name/existing-destination tests; creates dir with `exist_ok=False`, validates, writes atomically, cleans up on failure. |
| **GFF-08** | Copy project path to clipboard | `Workspace.tsx:161-169`, `284-294` → `navigator.clipboard.writeText(project.path)` | **WORKING** (loopback secure context; runtime not automated) | **WORKING** (WebView2 secure loopback context; runtime not automated) | **WORKING** | Errors silently ignored; no failure feedback (R-06). |
| **GFF-09** | Save workflow / presentation edits to project YAML | `WorkflowEditor.tsx:328-376`, `PresentationEditor.tsx:458-521` → `POST /api/projects/update` → `update_project_document` (`persistence.py:226-249`) | **WORKING** | **WORKING** | **WORKING** | Backend tests: atomic write, validation, path preservation, failure leaves file untouched (`test_app_persistence.py`); React flow manual. |
| **GFF-10** | Save branding to sidecar `branding.yaml` | `PresentationEditor.tsx:481-489` → `POST /api/projects/branding` → `update_branding` (`projects.py:335-411`) | **WORKING** on valid in-project sidecar; **security gap** | **WORKING** on valid in-project sidecar; **security gap** | **PARTIALLY WORKING** | Sidecar preservation/update tested (`test_sidecar_branding_is_editable_without_touching_project_yaml`). Path containment is not enforced for the sidecar reference (S-01). |
| **GFF-11** | Custom font picker (Choose/Replace font file) | `PresentationEditor.tsx:2225-2241` → `api.chooseFont()` → `POST /api/dialogs/font`; packaged `desktop.py:58-65`; dev `dialogs.py:38-57` | **UNKNOWN** (tkinter fallback; failures silent) | **UNKNOWN** (pywebview cross-thread risk; untested) | **UNKNOWN** | Endpoint only verified with injected callback. Font upload path is otherwise tested (GFF-12). |
| **GFF-12** | Upload/copy custom font into project `fonts/` | `PresentationEditor.tsx:2231-2238` → `api.uploadFont(path)` → `POST /api/projects/branding/font` → `ProjectService.store_font_file` (`projects.py:413-515`) | **WORKING** once a path is obtained | **WORKING** once a path is obtained | **WORKING** | Tests: valid TTF/OTF copied atomically, duplicate suffixing, in-place reuse, invalid/missing/too-large rejected, forward-slash relative reference (`test_app_presentation.py`, `test_app_api.py`). Copy happens immediately before save (R-03 / L-07). |
| **GFF-13** | Remove custom font reference | `PresentationEditor.tsx:2259-2265`, `2416-2424`; save via GFF-09/GFF-10 | **WORKING** | **WORKING** | **WORKING** | Clears `fontFile` in the draft/saved branding only; copied file is intentionally not deleted (documented limitation L-07). |
| **GFF-14** | Reload latest project document after stale conflict | `WorkflowEditor.tsx:278-295`, `PresentationEditor.tsx:355-372` → `POST /api/projects/open` with `documentPath`, then `GET /api/projects/document` | **WORKING** | **WORKING** | **WORKING** | Reuses tested open/document endpoints. Side effect: `_open_file` calls `_remember`, so reload updates recent order/time (R-07). |
| **GFF-15** | Discover/read latest verification report | `VerificationEditor.tsx:103-105`, `220-289` → `GET /api/projects/verification` → `VerificationService.latest` / `_find_latest` (`verification.py:82-161`) | **WORKING** | **WORKING** | **WORKING** | Tests cover reports in `output/verification/` and direct run folders, invalid report errors. Discovery lacks symlink/junction containment safeguards compared with rendering (S-02, R-05). |
| **GFF-16** | Run verification and write report/events | `VerificationEditor.tsx:162` → `POST /api/projects/verification/run` → `start_run` / `_allocate_run_dir` (`verification.py:167-228`) | **WORKING** | **WORKING** | **WORKING** | Engine run path and jobs tested. Output root allocation does not reject a pre-existing symlink/junction `output/verification` (S-02). |
| **GFF-17** | Render preflight filesystem reads | `ExportWorkspace.tsx:65` → `GET /api/projects/render/preflight` → `RenderService.preflight` / `_default_preflight_runner` (`rendering.py:236-299`, `1147-1175`) | **WORKING** | **WORKING** | **WORKING** | Tests verify read-only reuse of doctor + narration; absolute project paths sanitized (`_sanitize_preflight_text`, `rendering.py:220-233`). |
| **GFF-18** | Run render and write run folder/report/manifest/video | `ExportWorkspace.tsx:143` → `POST /api/projects/render/run` → `RenderService.start_run` / `_allocate_run_dir` / `_execute` (`rendering.py:1263-1439`) | **WORKING** | **WORKING** | **WORKING** | Extensive service tests: fresh run dirs, hashes, atomic manifest/report, failure safe. Output root allocation symlink gap (S-02). |
| **GFF-19** | Discover latest render, read manifest/evidence, list typed artifacts/keyframes | `ExportWorkspace.tsx:78,101,145` → `GET /api/projects/render` → `RenderService.latest`, `_find_latest`, `_artifact_files` (`rendering.py:879-931`, `1085-1141`, `1226-1257`) | **WORKING** | **WORKING** | **WORKING** | Tests cover fresh/incomplete/failed/succeeded runs, artifact allow-list, symlink escape rejection, keyframe filtering. |
| **GFF-20** | Open output folder | `ExportWorkspace.tsx:172-190`, `582-602` → `POST /api/projects/render/open-folder` → `RenderService.open_folder` (`rendering.py:1203-1224`) → `_default_folder_opener` (`rendering.py:378-400`, `os.startfile`) | **WORKING** (Windows; backend tested with injected opener; real Explorer launch manual) | **WORKING** (no pywebview UI-thread callback; backend tested; Explorer launch manual/unverified) | **WORKING** | Tests: explicit action only, rejects unknown/traversal/symlink runs, safe error codes (`test_open_folder_*`). `runId` regex + project containment verified. |
| **GFF-21** | Preview render artifacts (video, image, text/report; keyframes) | `ExportWorkspace.tsx:604-606`, `903-974` → `api.renderArtifact` (`api.ts:109-152`) → `GET .../artifacts/{key}` → `_serve_artifact` (`api.py:418-484`) | **WORKING** (blob fetch in secure loopback; browser video codec support expected) | **UNKNOWN** for video playback (WebView2 H.264/AAC + blob media unverified); image/text path implemented | **PARTIALLY WORKING** | Backend artifact auth/allow-list/range/symlink tests exist (`test_artifact_*`). Frontend does full-blob fetch, not range streaming (R-04). Existing checklist records WebView2 codec check as manual/unverified. |
| **GFF-22** | Download artifacts (video, reports, keyframes, logs, failure image) | `ExportWorkspace.tsx:750-768`, `796-805` → same artifact endpoint → Blob + `URL.createObjectURL` + `<a download>` | **WORKING** expected (browser download behavior; runtime not automated) | **UNKNOWN** (WebView2 download handling/destination not verified; immediate `revokeObjectURL(..., 0)` race risk) | **PARTIALLY WORKING** | Server serves fixed filenames and `Content-Disposition: inline`; frontend overrides via anchor `download`. Whole-file memory cost (R-04). No packaged download test exists. |
| **GFF-23** | Persist recent-project history | `ProjectService._open_file` → `_remember` (`projects.py:132-145, 252`), `forget_recent` (`147-157`) | **WORKING** | **WORKING** | **WORKING** | Tests: persistence, cap, corrupt history tolerated; write failures intentionally swallowed. No UI to remove recent entries (backend method unused). |
| **GFF-24** | Load project document and read referenced sidecar/assets | `ProjectService._open_file` (`projects.py:236-253`) → `load_project` (`config.py:167-189`) | **WORKING** (valid projects) | **WORKING** (valid projects) | **WORKING** | Reads `workflow.yaml`, optional `branding` sidecar, resolves relative URL/font/audio paths in memory. Sidecar reference is not contained to project folder (S-01). |

### 3.2 Absent or promised capabilities (5, all NOT IMPLEMENTED)

| ID | Capability | Where promised / related surface | Status | Notes |
|---|---|---|---|---|
| **A-01** | Open a project by choosing a **folder** in the native picker | Dashboard copy: "Choose a project folder or workflow YAML file with the native file picker." (`Dashboard.tsx:278`) | **NOT IMPLEMENTED** | Both packaged (`OPEN_DIALOG` with YAML filters) and tkinter (`askopenfilename`) providers select files only. Backend `resolve_project_file` does accept directory paths (`persistence.py:41-49`; `test_open_project_from_directory_and_file`), but no UI reaches it with a folder. |
| **A-02** | Reveal/open the project folder (or verification report folder) in Explorer | No control in Workspace/Overview/Verification; only Export has open-folder | **NOT IMPLEMENTED** | Only render output folder has an open-folder action (GFF-20). |
| **A-03** | Browse/import background audio file | Presentation audio section says path is preserved and not edited here (`PresentationEditor.tsx:2731-2732`) | **NOT IMPLEMENTED** | Planned for a later narration/audio milestone; no file picker exists today. |
| **A-04** | Import narration audio/script assets | Narration Studio is disabled/upcoming (`Workspace.tsx` upcoming sections; checklist GUI-06 planned) | **NOT IMPLEMENTED** | Placeholder section only; no file controls. |
| **A-05** | Browser-native `<input type="file">`, drag-and-drop upload, `showOpenFilePicker`/`showDirectoryPicker` | Frontend source-wide search | **NOT IMPLEMENTED** | Zero occurrences. All picker interactions are path-string round trips through `/api/dialogs/*`, which is the architectural root of GFF-01/05/11. |

---

## 4. Status summary

| Primary classification | Active interactions (24) | IDs |
|---|---:|---|
| **WORKING** | 18 | GFF-02, 03, 04, 06, 07, 08, 09, 12, 13, 14, 15, 16, 17, 18, 19, 20, 23, 24 |
| **PARTIALLY WORKING** | 3 | GFF-10, GFF-21, GFF-22 |
| **UNKNOWN** | 3 | GFF-01, GFF-05, GFF-11 |
| **BROKEN** | 0 | none confirmed by code/tests in this audit |
| **PLACEHOLDER** | 0 active | Narration/Recording sections are placeholders, but no file controls are rendered inside them; tracked as A-04 |
| **NOT IMPLEMENTED** (absent/promised) | 5 | A-01 through A-05 |
| **Total audited items** | **29** | **24 active + 5 absent/promised** |

**Important caveat on the three UNKNOWN items:** They are not the only interactions touched by native runtime; they are the three whose *primary mechanism* is a native dialog invoked through an HTTP request into a UI toolkit. Their APIs are tested with injected callbacks, so the backend is sound; the native picker boundary is the untested and fragile part.

**Verified vs untested summary**

- Verified by code: all 24 paths above, including frontend event handlers and backend filesystem operations.
- Verified by existing automated tests (repository inspection): project create/open/preview/recent, persistence/atomic writes, validation, sidecar branding happy path, font validation/copy, verification service/jobs, render service/manifest/artifact containment/range/open-folder with injected opener, API security (auth/Host/Origin/no wildcard CORS, static traversal), static bootstrap.
- Untested in this audit: every native Windows picker (packaged WebView2 and tkinter), actual `os.startfile` Explorer launch, WebView2 video playback and blob download, clipboard copy path, real drag/save interactions in React UI, large-file memory behaviour, and any frozen packaged build.

---

## 5. Architecture findings — why “Open output folder” works while other pickers may not

### 5.1 The working pattern in Export Workspace

`Open output folder` is structurally different from all native pickers:

1. **Backend-owned, ID-based target.** The frontend sends only `runId` to `POST /api/projects/render/open-folder` (`api.ts:231-235`, `ExportWorkspace.tsx:172-190`).
2. **Strict containment validation happens in the backend.** `_resolve_run_dir` checks the run ID regex, resolves `<project>/output/render`, verifies containment with `relative_to`, rejects symlinks/junctions and verifies the exact run directory (`rendering.py:799-825`). Tests cover traversal, unknown runs and symlink escape (`test_open_folder_rejects_*`, `test_open_folder_rejects_symlink_escape`).
3. **No UI-toolkit callback is involved.** `_default_folder_opener` calls `os.startfile(str(folder))` directly from the Python server/worker process (`rendering.py:378-400`). It does not need the WebView2 UI thread, the pywebview window object, or a modal dialog. ShellExecute/Explorer can be launched from the HTTP handler thread without touching the embedded browser.
4. **Explicit success/error contract.** Errors map to stable codes (`open_folder_failed`, `open_folder_unsupported`, `render_run_not_found`), and the UI shows `folderFeedback` inline (`ExportWorkspace.tsx:592-601`).
5. **Not automatic.** Opening Explorer only occurs on explicit user action; tests assert no automatic open after render.

### 5.2 Why project/folder/font pickers are different

All native pickers use this round trip:

```
frontend button
  -> POST /api/dialogs/{project|folder|font}
  -> HTTP request handled on a ThreadingHTTPServer worker thread
  -> desktop.py callback -> window.create_file_dialog(...)      [packaged]
     or dialogs.py -> tkinter Tk()/filedialog on that thread   [browser mode]
  -> returns path string or None
  -> frontend sends the absolute path string back to
     /api/projects/open, /api/projects/preview, /api/projects/create,
     /api/projects/branding/font
```

Architecture problems revealed:

1. **UI-thread affinity is not handled.** `desktop.py:40-47` calls `pywebview`'s `window.create_file_dialog` directly from the HTTP handler thread. Native Windows file dialogs and WinForms/WebView2 windows require correct apartment/UI-thread marshaling; calling them from a background HTTP thread is a high-risk path that can throw or hang. There is no dispatcher, queue, or main-thread handoff in `desktop.py` or `runtime.py`. This is the most likely reason a packaged picker could do nothing while Open Folder still works. It is a code-inspection hypothesis until tested on a packaged Windows/WebView2 run.
2. **Every failure is converted into “cancel”.** `desktop.py:43-44` and `dialogs.py:34-35, 56-57, 78-79` swallow all exceptions and return `None`. The API then returns `{"path": null}`, which the frontend treats exactly like a user cancel (`if (result.path) ...`). A missing Tk, a headless session, a thread-affinity error, or a missing pywebview callback is invisible to the user and to logs. There are no error codes or diagnostics.
3. **Only injected callbacks are tested.** `test_dialog_endpoints_use_injected_callbacks` replaces the dialog provider with lambdas returning constants. That proves the route and JSON shape, but never exercises `window.create_file_dialog`, Tk creation, threading, or cancellation/error paths.
4. **Browser dev fallback is fragile and optional.** `tkinter` is not listed as a dependency and `--browser`/`--dev` rely on a local Tk installation and an interactive desktop session. If unavailable, every picker silently does nothing. Server logs do not report it.
5. **No fallback path entry.** Parent folder input is `readOnly` (`CreateProject.tsx:125-133`), open project has no path field, and fonts require picker + upload. If pickers fail in packaged mode, a fresh install with no recents cannot open an existing project at all; create can only use the prefilled home directory; custom fonts are impossible.
6. **Picker result is a raw absolute path string.** The frontend echoes an absolute path back to the backend (`open`, `preview`, `create`, `branding/font`). Although the local API is token-protected and loopback-only, this makes path validation a duplicated concern in every endpoint and means UI state can replay/tamper with paths. Contrast Open Folder, where the frontend sends an opaque validated ID.
7. **Concurrency is not controlled.** Dialog endpoints are synchronous HTTP POSTs; the request thread stays blocked while the modal is open. `CreateProject` does not disable its Choose button while the request is pending, and `App.pickProject` does not set `busy` until after a path returns. Repeated clicks can queue multiple dialogs/threads. There is no timeout/cancellation.

### 5.3 Other architectural observations

- **Backend-only disk access is consistently maintained (good).** The frontend never accesses disk directly; it only sends paths/IDs to the authenticated local API. Static asset serving is contained (`api.py:502-512`), traversal is tested, and artifact serving is allow-listed.
- **Atomic writes are good.** YAML, branding sidecars, fonts, manifests and reports use same-directory temp files, `fsync`, `os.replace`, and cleanup (`persistence.py:55-98`). Validation writes a temp YAML in the project folder and deletes it in `finally` (`persistence.py:147-185`).
- **Artifact serving has strong containment tests, but its frontend consumer re-implements streaming poorly.** The server supports `Range`, `HEAD`, chunked streaming and containment; the frontend fetches the entire blob every time (`api.ts:109-152`), so seeking/large video does not use server ranges.
- **Two output/verification discovery implementations differ in safety.** Render `_find_latest` and `_resolve_run_dir` explicitly reject symlinks and check containment (`rendering.py:799-825, 1226-1257`), while verification `_find_latest` follows directories/reports with no symlink checks and relies on `relative_to` later (`verification.py:118-135`, `109`). Run allocation in both services creates `output/...`/`run-*` without first rejecting a symlinked/junction output root.
- **Workflow/Presentation reload and save are safe but coupled to opening.** Reload calls `/api/projects/open` with the existing path, which re-registers the recent entry and resets UI state; this works but updates recent metadata on every save/reload (`projects.py:252`).
- **Verification has no file-sharing UI yet; it reads reports only.** No report download/open-folder exists; that is a gap rather than a broken control (A-02).

---

## 6. Security findings

Severity scale used in sections 6 and 7:

- **P0** — stop-ship: confirmed catastrophic data loss/security in normal flow.
- **P1** — high: core workflow blocked or uncontained filesystem write/read reachable through normal use.
- **P2** — medium: reliability/security weakness with workaround or restricted trigger.
- **P3** — low: polish, edge case, or defense-in-depth.

### Security positives (verified by code/tests)

- Loopback binding `127.0.0.1` with per-launch random token (`api.py:551-604`); token compared with `hmac.compare_digest` (`api.py:216-222`).
- `Host` allow-list and `Origin` validation, no wildcard CORS (`api.py:202-214`, `355-364`); JSON-only POST/PUT with `MAX_BODY_BYTES = 1_000_000` (`api.py:331-353`); generic error envelopes without tracebacks (`api.py:183-196`); security headers and CSP (`api.py:49-53`, `539-544`).
- Static asset path traversal blocked (`api.py:502-512`; test covers `/../` and `%2e%2e`).
- Render artifact access is typed/allow-listed, run IDs regex-constrained, files contained via `relative_to`, symlinks per component rejected, auth required, range parsing bounded (`rendering.py:799-931`, `1181-1224`; API `418-484`; tests `test_artifact_*`).
- Render open-folder action requires explicit call, validates run containment, rejects symlink escape (`rendering.py:799-825, 1203-1224`; tests `test_open_folder_*`).
- Frontend uses `Authorization: Bearer` header; artifact serving uses fixed filenames/media types; no arbitrary path query endpoint exists.
- Font upload validates extension, size (20 MB), and real TTF/OTF via Pillow before copying, never overwrites, uses safe sanitized filename (`projects.py:413-515`).

### Findings

**S-01 — P1 — Sidecar branding path is not contained to the project folder (read and write).**  
`ProjectService._branding_sidecar` returns `(reference, session.path.parent / reference)` without resolving/validating containment (`projects.py:316-321`). `load_project` reads that sidecar on project open (`config.py:173-176`), and `update_branding` writes it with `atomic_write_text(sidecar_path, ...)` when branding is edited (`projects.py:371-402`). A crafted project with `branding: ../../outside.yaml` (or an absolute Windows path) causes an out-of-project read on open and an out-of-project YAML overwrite on save, even though the branding content is field-validated. This also affects GFF-24 and GFF-10.  
*Recommendation:* canonicalize and require the sidecar target to remain inside the project directory (reject absolute references, `..`, symlink/junction escapes); add tests for read and write escape attempts. Keep legitimate in-project sidecars and CLI compatibility for existing valid projects. Consider the same containment rule for `branding.font_file` references saved through the API (backend accepts an arbitrary `font_file` string; GUI only sends stored relative paths).

**S-02 — P2 — Output root symmetry/containment is inconsistent; verification discovery lacks symlink checks and run allocation follows existing links.**  
`RenderService._find_latest`/`_resolve_run_dir` and `_allocate_run_dir` allocate `output/render` without checking whether `output` or `output/render` is a symlink/junction before `mkdir`. `VerificationService._allocate_run_dir` similarly creates `output/verification` without checking; `VerificationService._find_latest` follows `base` and child entries without symlink rejection and then calls `report_path.relative_to(project_dir.resolve())` (`verification.py:109`, `118-135`), which can raise an unhandled `ValueError` → generic 500 if a link resolves outside. A prepared project folder with a linked output directory can redirect generated render/verification files outside the project. Existing artifact/open-folder containment is good; apply the same helpers everywhere.  
*Recommendation:* shared `resolve_contained_dir` / `ensure_safe_output_dir` helper used by both services; reject pre-existing symlink/junction output roots; test allocation and discovery escape attempts.

**S-03 — P2 — Native dialog failure is indistinguishable from cancel and can silently block all filesystem entry points.**  
`desktop.py:43-44` and `dialogs.py:34-35,56-57,78-79` catch everything and return `None`. No log, no error code, no UI message. Combined with the UI-thread concern (GFF-01/05/11), this is both a reliability and security/operational visibility issue: a failed picker looks like a user cancel; users may retry into multiple stacked dialogs.  
*Recommendation:* typed result contract (`selected` / `cancelled` / `failed` with stable code), log exception type without path secrets, surface actionable error in UI, and never silently convert failure to cancel.

**S-04 — P3 — Local API accepts absolute path strings from authenticated callers; dev token appears in URL query.**  
Endpoints `/api/projects/open`, `/api/projects/create`, `/api/projects/preview`, `/api/projects/branding/font` accept arbitrary path strings from callers holding the bearer token. The token is embedded in `index.html` served without auth (`api.py:515-527`) and put into the query string in `--dev` (`__main__.py:25-34`), visible in browser history/address bar. Mitigations: loopback-only, token per launch, Host/Origin checks, no wildcard CORS, JSON content-type requirement; any same-user local process can read user files anyway. Treat this as an accepted local trust model with hardening opportunities, not remote exposure.  
*Recommendation:* keep the loopback security model; avoid query-string token in docs/flows where possible (use fragment or bootstrap POST), and prefer server-issued selection handles/project IDs for filesystem actions so the API does not accept arbitrary paths where not required.

**S-05 — P3 — Error sanitization is inconsistent for project open/validation.**  
Preflight sanitizes absolute project paths (`rendering.py:220-233`), and API internal errors are generic, but `ProjectService._open_file` embeds the raw loader exception in the returned `ValidationError` message (`projects.py:243-247`), which can include paths or detailed parser/asset locations. Local UI only, so low risk; audit for path leakage consistency. Also raw `yaml` error messages may be verbose.  
*Recommendation:* map parse/model failures to bounded user-facing messages with safe details/field locations.

**Security threat-model notes**

- No arbitrary file-write endpoint outside the opened/created project except S-01/S-02 paths. Font copy writes only into the open project `fonts/`, but an API caller with the token could point `/api/projects/open` at any readable YAML and `/api/projects/branding/font` at any readable TTF/OTF. This is same-user local capability by design.
- `render/open-folder` is the safest file-operation pattern in the codebase (ID + containment + explicit action) and should be generalized, not bypassed.

---

## 7. Reliability and UX findings

**R-01 — P1 — Native picker dispatch is the highest-risk core-flow failure point.**  
See 5.2. Packaged WebView2 pickers call `window.create_file_dialog` from HTTP worker threads with no main-thread handoff; browser dev depends on tkinter on a worker thread. All errors become `None`. A fresh launch with picker failure cannot open an existing project (no recents path, no manual path entry), cannot choose a custom parent folder (home default only), and cannot upload custom fonts. This requires packaged manual testing and an architectural fix; it is the recommended first remediation slice.

**R-02 — P2 — Dashboard copy promises folder-or-YAML opening, but the picker is YAML-file-only.**  
`Dashboard.tsx:278` says "Choose a project folder or workflow YAML file with the native file picker." Packaged `desktop.py:51-57` uses `OPEN_DIALOG` with `*.yaml;*.yml`/all files; tkinter uses `askopenfilename` (`dialogs.py:60-79`). Backend `resolve_project_file` supports directories and tests only the service path, not a UI route to it (A-01). Either provide a real folder choice or correct the copy; this is a product decision.

**R-03 — P2 — Font upload creates project files before save, leaving orphans.**  
`chooseCustomFont` calls `api.uploadFont` immediately (`PresentationEditor.tsx:2225-2238`), which copies into `<project>/fonts/`; only the reference is saved later. Cancel/discard/replace leaves copied files, and repeated replacements create `-2`, `-3` files. This is documented as intentional limitation L-07 in `docs/GUI_FINAL_ACCEPTANCE_CHECKLIST.md`, and tests assert duplicate suffixes. It is not a data-loss bug, but it is untracked mutation during an unsaved draft. Consider staging/cleanup or a clear "fonts may remain in project folder" disclosure.

**R-04 — P2 — Large artifact preview/download is inefficient and packaged behavior is unverified.**  
The frontend fetches the entire artifact as a blob (`api.ts:109-152`) for both preview (`VideoPreview`/`ArtifactViewerBody`) and download; server range support is unused. Memory roughly doubles for large walkthrough videos; downloads revoke the object URL at 0ms (`window.setTimeout(..., 0)`, `ExportWorkspace.tsx:762`), which is a race risk with WebView2/Chromium download startup. In-app video preview and anchor downloads are not verified in packaged WebView2 (checklist records WebView2 H.264/AAC playback as manual). Server-side filename/type handling is safe and fixed; this is client/media delivery risk.  
*Recommendation:* scoped short-lived media ticket URL or authenticated streaming contract usable by `<video src>` and downloads; verify WebView2 playback/download; avoid full-file blob duplication; delay revocation/use completion events.

**R-05 — P2 — Verification discovery robustness lags render discovery.**  
No symlink/junction checks in `VerificationService._find_latest`; `relative_to` can throw 500 on an escaped link; report reading validates JSON schema strictly (good) but a large number of run directories is scanned on every load (acceptable small scale). Align with rendering helpers (S-02).

**R-06 — P3 — Copy path gives no failure feedback; dialog buttons lack pending state/concurrency guard.**  
`Workspace.tsx:161-169` swallows clipboard errors and only shows "Copied" on success; on failure nothing happens. `CreateProject` Choose button is not disabled while `chooseFolder` awaits a modal; App's `pickProject` only sets busy after a path returns, so repeated clicks can start concurrent dialog requests (`App.tsx:150-158`, `CreateProject.tsx:46-53`). `PresentationEditor` does guard `fontBusy` (`2226-2227`).

**R-07 — P3 — Saving/reloading touches recent history timestamps.**  
`update_document`/`update_branding` reload via `_open_file`, which calls `_remember` (`projects.py:252, 309-310, 402, 410`). Every save/reload reorders recent projects and updates `lastOpenedAt`; semantically "last saved/reloaded" rather than "last opened". Minor, but can surprise users and interacts with future recent-management features.

**R-08 — P3 — Project name length mismatch.**  
Frontend allows 80 characters (`CreateProject.tsx:111`), backend rejects names >64 (`projects.py:172-173`). The preview shows the backend problem before submit, so it is not blocking, but the input constraint should match.

**R-09 — P3 — Dialog endpoints return `null` for BOTH cancel and failure; no timeout/cancellation.**  
See S-03/R-01. The HTTP request can hang for as long as a modal is open; the browser fetch has no timeout. If the window/picker loses focus or is hidden, UI button pending state (where present) stays busy.

**R-10 — P3 — Non-filesystem edge: no single-instance lock.**  
Two Vouchreel processes can edit the same project; save conflict detection via SHA tokens helps within editors but recent-file writes and opening sessions are not coordinated. Out of current scope, but relevant to future shared file infrastructure.

---

## 8. Recommended shared file/folder architecture

Do not fix each screen independently. Introduce one backend-owned file interaction layer and one dialog broker, while preserving the existing local API security model and the good patterns already in rendering.

### 8.1 Shared native dialog broker (fixes GFF-01/05/11 and R-01/S-03)

- Create a single `FileDialogService` in `vouchreel/app` with one operation per intent (`choose_project_file`, `choose_project_folder`, `choose_parent_folder`, `choose_font_file`, future `choose_audio_file`, `choose_save_location`).
- **Thread ownership:** in the desktop shell, marshal dialog requests onto the UI/STA thread using a supported pywebview mechanism or an explicit UI-thread dispatch queue; do not call `window.create_file_dialog` directly from `ThreadingHTTPServer` worker threads. In browser dev mode, use a clearly separate tkinter provider that detects missing Tk/display and reports an explicit unsupported/failure error instead of returning `None`. Document that native picker acceptance requires the packaged desktop path (existing L-09).
- **Typed outcome contract:** return `{outcome: "selected", path} | {outcome: "cancelled"} | {outcome: "failed", code, message}`. Never collapse errors into cancel. Log error type/code (no sensitive paths in logs).
- **Single-flight and UX:** server-side lock or request IDs prevent concurrent modals; frontend disables the invoking control while pending, shows a failure banner with retry guidance, and treats cancel as a normal no-op. Keep initial directory memory (last used) server-side, not in hidden paths.
- **Path trust:** after selection, either (a) return a short-lived opaque selection token that `/api/projects/open` / `/api/projects/create` / font upload redeems, or (b) validate the returned path immediately and restrict all follow-up operations to server-held state. Either way, centralize containment/validation; do not let each screen build filesystem semantics.
- If packaged packaging later adds a frozen app, bake explicit tests/smoke checks for dialog/WebView2 readiness.

### 8.2 Shared path policy / containment helper (fixes S-01/S-02, hardens GFF-07/10/12/15/16/18/24)

- One module (e.g. `vouchreel/app/file_policy.py`) with helpers:
  - `ensure_within(root, target, *, must_exist, allow_symlink=False)` resolving via `Path.resolve()` and checking `relative_to`, plus Python 3.12 `Path.is_junction()` where applicable.
  - `resolve_project_sidecar(session, reference)` constrained to `<project>/` for read and write; reject absolute paths and `..`; symlink/junction escapes rejected.
  - `ensure_safe_output_root(project_dir, relative)` for `output/render` and `output/verification` allocation and discovery, matching existing render artifact containment.
  - `safe_asset_reference(reference)` for project-relative font/audio/logo references stored in YAML; enforce forward-slash relative paths in new writes while preserving legacy projects read-only (or document migration).
- Use it consistently in `projects.py`, `persistence.py`, `rendering.py`, `verification.py`, `api.py`. Keep atomic writes and temp cleanup; add tests for `..`, absolute, UNC, symlink and junction cases on Windows.
- Font/audio upload lifecycle: either copy-on-save (stage in temp and commit only after YAML save) or explicitly retain copy-now and add orphan reporting/cleanup. Do not silently mutate project folders from cancelled drafts without disclosure.

### 8.3 Shared artifact/media access model (improves GFF-19/21/22, future GUI-06 audio)

- Keep the current typed artifact allow-list and containment code (it is the strongest part of the file boundary).
- Generalize it into a shared artifact registry/descriptor used by render artifacts, verification reports, and future narration/audio files.
- For large media, issue short-lived, session-authenticated, artifact-scoped streaming tickets usable as same-origin URLs in `<video>`/`<audio>` and download links, preserving Range (`206`), `HEAD`, fixed `Content-Type`/`Content-Disposition`. This removes full-blob memory duplication and anchors download behavior to the local server instead of relying on WebView2 blob/download heuristics. If blob fallback remains, defer URL revocation until download completion and test in packaged WebView2.
- Document/verify WebView2 H.264/AAC playback; keep "Open output folder" as the reliable fallback (already good).

### 8.4 Shared project-scoped folder open service (extends GFF-20 pattern, enables A-02)

- Generalize `RenderService.open_folder` into a server-side `ShellOpenService` accepting project-scoped target IDs (`project`, `renderRun:<id>`, `verificationRun:<id>`) rather than arbitrary paths.
- Validate target containment (reuse shared helpers) before calling the OS opener; keep explicit-action-only semantics, stable error codes, and injected opener for tests.
- This makes it safe to add "Open project folder"/"Open verification folder" later without opening a path traversal surface.

### 8.5 Recent-history separation and UI honesty

- Keep recent history in user config, independent of project files. Update `_remember` only on true open/create or explicit refresh, not on every internal reload/save, or rename behaviour in docs/tests intentionally.
- Align UI copy with picker capabilities: either add a real folder picker mode or change "project folder or workflow YAML file" copy; align project name `maxLength` to 64.
- Add explicit error feedback for clipboard copy, and disable picker buttons during dialog requests.

---

## 9. Prioritized remediation plan

| Priority | Items | Rationale / next action |
|---|---|---|
| **P0** | None confirmed | No confirmed normal-flow catastrophic data loss/security issue from this audit; packaged native-picker runtime must be proven before calling file access working. |
| **P1** | **1. Dialog broker + typed outcomes + packaged WebView2 verification** (GFF-01/05/11, S-03, R-01, R-09). **2. Sidecar/asset containment fix** (S-01, GFF-10/24). | First slice (next implementation work): implement main-thread dialog dispatch or supported pywebview bridge, explicit selected/cancelled/failed contract, single-flight pending state, failure UX; add backend tests for outcome/failure and containment tests for sidecar read/write. Run packaged Windows manual picker test before/after. Without #1, opening existing projects/custom fonts/folder choice may be unusable in the primary acceptance environment; without #2, crafted project can write outside project on save. |
| **P2** | Verification/render output-root symlink+discovery containment (S-02/R-05); choose folder-picker vs copy fix (A-01/R-02); artifact streaming/media ticket + packaged WebView2 playback/download verification (R-04/GFF-21/22); font upload orphan policy (R-03/L-07); dialog concurrency guards (R-09). | Harden file boundary and remove untested media/download assumptions; do after/alongside P1 file layer. Keep scope small and test-driven. |
| **P3** | Clipboard failure feedback (R-06); recent timestamp semantics on save/reload (R-07); name length alignment (R-08); error sanitization consistency (S-05); dev token URL hygiene (S-04); generalize open-folder to project/verification folders when needed (A-02); single-instance coordination (R-10). | Polish and defense-in-depth; no blocker for current GUI flows. |

**Recommended next implementation slice (do not start here in this audit):** "GUI File/Dialog Foundation — Slice 1" focused on P1 items only:

1. Backend `FileDialogService` outcome model + single-flight + injected provider tests; desktop shell UI-thread dialog dispatch; remove silent exception swallowing; browser-dev fallback reports explicit failure.
2. Frontend update for typed dialog results, pending-disabled controls, cancel vs error UX; preserve existing layout/visuals.
3. Shared project containment helper applied to branding sidecar read/write and font reference validation, with traversal/symlink/junction tests.
4. Packaged Windows manual smoke of Open project, Create parent folder, Choose font, cancel/error paths; record results before broader file/folder UX work.

No GUI-06/recording/audio work should start until P1 picker/containment gates pass.

---

## 10. Test strategy and manual inspection gaps

### 10.1 Automated tests to add or extend (recommended; not implemented in this audit)

**Backend unit/API tests**

- Dialog service contract tests with injected provider returning selected, cancelled, raising exception, hanging/concurrent request; assert HTTP error code/outcome shape and no coordinate collapse; single-flight lock rejects or serializes second request; provider exception does not leak path/traceback.
- Desktop/browser provider tests where testable: monkeypatch `window.create_file_dialog` / tkinter to assert main-thread dispatch path and failure reporting; direct tests of `desktop.choose`/dialog wrappers for exception → explicit failure (currently untestable because swallowed).
- Containment tests for sidecar branding: `../../escape.yaml`, absolute Windows path, symlink/junction file and directory, valid in-project sidecar still works; assert no external file read/write and no external YAML overwritten on save.
- Output-root containment tests for both render and verification: pre-created symlink/junction `output/render` / `output/verification` rejected on allocation and discovery; verification symlink report doesn't produce 500/path leak; legitimate nested run dirs work.
- Artifact/media streaming ticket tests (if introduced): auth, expiry, run/artifact scope, Range/HEAD, Content-Disposition filenames, path traversal rejection, cross-project rejection.
- Font upload: staged/cancel cleanup if adopted; existing duplicate/invalid/size tests remain baseline. Add race/oversize-if-changed case if tightening.
- Project folder open (when added): extend `resolve_project_file`/open route tests; if picker folder capability added, ensure directory selection path opens same validated session.
- Recent history: separate save/reload from open timestamp (as decided); corrupt/concurrent write stays tolerant.

**Frontend pure checks (existing Node pattern, no new deps)**

- Add pure helper checks for dialog response reducer (`selected`/`cancelled`/`failed` message mapping), busy/single-flight state, copy failure message, and media/download URL handling if refactored.
- Existing checks that must stay green: `check:export-presentation`, `check:workflow-draft`, `check:presentation-draft`, `check:verification-presentation`, `check:layout-utilities`, plus `npm run build`.
- Note: currently no React UI test runner or browser E2E harness exists in `frontend/`; introducing Playwright/WebView2 automation is a future infrastructure decision, not part of this audit.

### 10.2 Manual inspection matrix (required before marking file interactions working)

Run on a packaged Windows desktop build (WebView2) and separately in browser dev mode where relevant; use disposable projects outside version control.

1. **Fresh packaged launch, no recent projects:** click Open project 3× sequentially; assert one native dialog at a time, owned/focused, cancel returns cleanly with no error, X close equivalent to cancel; verify no second dialog from double-click. Select a valid YAML; select a nonexistent/corrupt YAML; verify errors are visible and project state unchanged. Verify folder selection (if implemented) or copy corrected.
2. **Create project:** choose parent via picker; cancel preserves previous path; pick path with spaces/Unicode; choose read-only folder → visible error; create valid → folder + `workflow.yaml`; attempt duplicate/invalid/reserved names; verify default home works even if dialog fails, and dialog failure shows actionable message (not silent).
3. **Font picker/upload:** choose valid `.ttf` and `.otf`, cancel, replace; upload invalid extension, corrupt font, >20 MB; inspect `<project>/fonts/`; discard/cancel edits and verify orphan behavior matches documented policy; verify font selection persists and clears reference on Remove.
4. **Project document/sidecar:** edit workflow/presentation; externally modify YAML → stale banner → reload latest; sidecar project save only touches sidecar; craft sidecar traversal project and verify GUI refuses/does not write outside project; verify recent list timestamp/reorder behavior after save/reload.
5. **Verification:** run verification → report discovered; corrupt report → safe error; place symlinked/junction report or output folder → verify rejected safely/no 500; verify no report download/open-folder exists (until A-02 implemented).
6. **Render/Export:** start render to completion; Open output folder opens exactly the run dir in Explorer (and never auto-opens); preview MP4 playback + seek in packaged WebView2 (H.264/AAC) and browser; preview image/text/report/keyframes; download each artifact type in packaged WebView2 and browser and note actual save dialog/default location/filename; verify large MP4 memory behavior; verify immediate revoke doesn't lose download; test missing/moved run folder error.
7. **Copy path:** copy in packaged WebView2 and browser, paste verify exact path; simulate clipboard failure and confirm feedback (currently none).
8. **Browser dev modes:** run `--browser` and `--dev` with Vite; verify tkinter pickers open/fail visibly (including headless/no-Tk case), token in query for `--dev` is understood as dev-only, CORS/origin still blocks external origins.
9. **Concurrency:** click dialog-triggering buttons rapidly and double-submit; verify disabled/pending UI and single dialog; close window while dialog open; verify shutdown doesn't hang/orphan processes.

### 10.3 Manual inspection gaps in this audit

- No packaged Windows/WebView2 build was launched; no frozen executable/installer definition exists in the repository to test.
- No native pywebview `window.create_file_dialog`, tkinter fallback, Explorer `os.startfile`, WebView2 playback, WebView2 download, clipboard, or drag/React UI interaction was executed.
- No GUI-level browser automation exists; checks are pure TypeScript helpers only.
- The cross-thread pywebview dialog concern is a code-inspection hypothesis based on thread ownership; it must be confirmed/denied with a packaged runtime test before concluding exact failure mode.
- No screenshot/visual capture was taken as part of this investigation (per task constraints); Part A spacing was verified by CSS inspection and build only.
