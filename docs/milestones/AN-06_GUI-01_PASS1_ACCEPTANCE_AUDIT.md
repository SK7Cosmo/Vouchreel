# AN-06 — GUI-01 Pass 1 Acceptance Audit

**Date:** 2026-12-30
**Type:** Independent audit (read-only; no implementation changes made)
**Subject:** Vouchreel GUI-01 Pass 1 — application shell, dashboard, project creation, workspace foundation, design system and brand lockup

---

## 1. Executive Summary

GUI-01 Pass 1 was exercised from a fresh local application instance. The
frontend production build succeeds, the backend application test suite passes
(28/28), a broader regression run passes (734 passed, 2 skipped), and a live
browser session against the real local API verified navigation, validation,
project creation, workspace opening, copy-path feedback, deferred-section
placeholders and responsive behaviour with zero page errors and zero horizontal
overflow from 1480px down to 760px.

Visual inspection of the captured application screenshots confirms a coherent
premium dark-navy/emerald/cyan identity, a balanced bento dashboard, a
consistent shell across dashboard/create/workspace, and a refined sidebar
brand lockup derived from the actual master artwork. No fabricated metrics or
simulated progress were found.

One moderate finding remains: the primary typeface is loaded from Google Fonts
at runtime, so a fully offline desktop launch falls back to Segoe UI and loses
the approved Plus Jakarta Sans typography. Several minor (P3) polish items were
also noted. No P0 or P1 findings exist.

**Decision: PASS WITH NOTES.**

---

## 2. Audit Scope

1. Application shell and navigation
2. Home / Project Dashboard
3. Create Project experience
4. Project Workspace foundation
5. Shared design system
6. Brand identity and sidebar lockup
7. Responsive desktop behaviour
8. Architecture / regression / scope preservation
9. Build and test verification

Out of scope: deferred studio functionality (Recording, Workflow Editor,
Narration, Presentation, Verification, Export).

---

## 3. Evidence Inspected

**Source**

- `frontend/src/App.tsx` — shell, sidebar, navigation, view state
- `frontend/src/screens/Dashboard.tsx`, `CreateProject.tsx`, `Workspace.tsx`
- `frontend/src/icons.tsx` — `BrandMark`, icon set
- `frontend/src/styles.css` — tokens, shell, bento, responsive rules
- `frontend/index.html` — font links
- `frontend/src/api.ts`, `types.ts` — unchanged API contract
- `frontend/package.json` — dependency list
- `vouchreel/app/api.py` — endpoints (`/api/app/info`, `/api/jobs`,
  `/api/projects/recent|current|preview|create|open|close`,
  `/api/dialogs/folder|project`)

**Brand assets**

- `branding/master-logo.png` (1254×1254, 972,475 bytes,
  SHA-256 `B1A9216D…4BC270C6`, LastWriteTime 2026-12-30 21:13:43 — unchanged)
- `branding/variants/{symbol,lockup-compact,lockup-full}.png` + `README.md`
- `frontend/src/assets/brand-symbol.png`

**Screenshots** (`docs/screenshots/gui-01-pass1/`)

- Before brand refinement: `01-dashboard-empty-state.png`, `05`, `07`
- After brand refinement: `09-brand-lockup-after.png`,
  `10-brand-lockup-crop.png`, `11-brand-narrow-1000.png`,
  `12-brand-icon-rail.png`
- Dashboard: `01`, `06-dashboard-recent-projects.png`,
  `08-production-workflow.png`
- Create: `02-create-project.png`, `03-create-validation.png`
- Workspace: `04-project-workspace.png`, `05-workspace-upcoming.png`

**Live runtime probe** (Chromium via Playwright against the real
`Application` local server, 1480×940 and resized to 1280/1000/960/760):

- Workflow stages rendered: `Project Setup, Recording, Verification,
  Presentation, Rendered Output`
- Validation: empty / whitespace → “Enter a project name.” (submit disabled);
  `con` → reserved Windows name; `a/b` → forbidden characters; `lead.` →
  trailing period — all rejected and submit disabled
- Create: folder and `workflow.yaml` created on disk; workspace opened
- Workspace sidebar: 9 nav entries (Studio + project sections); deferred
  sections show “Not available in GUI-1”
- Copy path: button label → “Copied”; clipboard contained the project path
- Recent projects: 2 rows rendered from real API data
- Overflow check at 1280×800, 1000×700, 960×640, 760×600: no document/body
  horizontal overflow, no clipped elements
- Font check: `document.fonts.check('16px "Plus Jakarta Sans"')` → true
- Runtime: zero `pageerror` events

---

## 4. Branding Assessment

**Master preserved.** `branding/master-logo.png` is unchanged (hash/timestamp
above). It is a single flattened raster with the symbol, wordmark and tagline
baked in; derived variants are faithful crops, not redraws or reconstructions.

**Variants.** `symbol.png` (transparent rounded-corner symbol),
`lockup-compact.png` (symbol + wordmark), `lockup-full.png` (symbol + wordmark
+ tagline) — all derived from the master. `branding/variants/README.md`
documents intent and the limitation that no vector source is available.
Absence of SVG is acceptable per the master's flattened nature.

**Sidebar lockup** (`App.tsx:141–147`, `styles.css` `.sidebar-brand` /
`.brandmark-img` / `.brand-sub`; screenshots `10` and `09`):

- 40px symbol at natural aspect ratio (no stretching)
- 21px/800 "Vouchreel" wordmark; 10.5px semibold sentence-case tagline
  "Workflows Worth Watching." on a single line, subordinate cyan color
- Earlier capture (`01`) shows the legacy approximated mark and uppercase
  micro-tagline; the refinement (`09`/`10`) is a clear improvement
- At 390px icon rail (`12`), the lockup collapses to symbol-only — no clipping
- Tagline measured fits its box (`scrollWidth == clientWidth`), no wrap
- Brand palette (navy, emerald/teal, cyan) applied consistently

---

## 5. Application Shell Assessment

`App.tsx` renders one 252px sticky sidebar for all views, with grouped nav
(Studio: Dashboard, Create project; project group: active project card and
seven workspace sections), active states (`aria-current="page"`), lock icons
for deferred sections, and a footer with Open/Close project, edition pill,
version and local-first note. Sidebar collapses to a 78px icon rail at
≤980px (rule in `styles.css`), with labels hidden and tooltips (`title`)
preserved on each control.

Verified: active state follows view, hover transitions exist, deferred items
carry `is-future` + lock icon, no horizontal overflow at 960/760 widths.
`icons.tsx` defines a consistent stroke icon set and `BrandMark` now renders
the real symbol crop.

---

## 6. Dashboard Assessment

`Dashboard.tsx` composition:

- **Welcome header** — distinct heading, supporting copy, primary Create /
  secondary Open actions, and a real metadata panel (Edition, Runtime,
  Version from `info` API). Not oversized (≈350px tall).
- **Recent projects** — real API rows with monogram avatar, name, path,
  last-opened relative time and `Folder missing` warning; hover reveals Open.
  When empty, an intentional empty state with primary CTA (`01`).
- **Action cards** — Create and Open (with path entry toggle) in a side stack.
- **Production workflow** — five connected stages with numbered indices and
  prose explicitly stating this describes the studio, not any single
  project's progress (`Dashboard.tsx:45, 253–256`; `08`). No percentages,
  completion states or fake activity.
- Footer shows version/local-first line.

Screenshot `06` confirms populated data, `08` confirms connected workflow
progression. Card spacing/alignment are consistent within the 12-col bento.

---

## 7. Project Creation Assessment

`CreateProject.tsx` presents a step strip (Name & location → Review
destination → Open workspace), numbered fields, live destination preview with
Ready / Needs-attention chips, inline problem list, error alert, Cancel and
primary "Create and open project" actions.

Live verification confirms the backend preview/create contract is preserved
(`api.preview`, `api.create` unchanged in `api.ts`), validation rejects empty,
reserved, forbidden-character and trailing-dot names, and successful creation
creates the folder + `workflow.yaml` and opens the workspace.

---

## 8. Workspace Assessment

`Workspace.tsx` now renders inside the shared shell rather than a separate
rail. It provides breadcrumbs (Dashboard › project › section), a valid-project
chip and yaml name, an overview with four real stat cards derived from
`project.workflow` (step count, assertions, narrated, validation), a workflow
step list, project details and a "Next" card. Copy-path shows a transient
"Copied" state (verified in live run). Deferred sections render an honest
`Not available in GUI-1` placeholder with the “nothing is simulated” note
(`05`).

---

## 9. Functional Verification

| Check | Result |
| --- | --- |
| App boots against local API | Pass (no page errors) |
| Sidebar navigation (Dashboard/Create/Workspace) | Pass |
| Dashboard loads real recent projects | Pass (2 rows from API) |
| Empty state | Pass (`01`) |
| Invalid project name rejected + submit disabled | Pass (4 cases) |
| Project creation succeeds | Pass (folder + `workflow.yaml`) |
| Workspace opens after creation | Pass |
| Copy path feedback | Pass (“Copied” + clipboard matches) |
| Deferred sections honest placeholder | Pass (`05`) |
| Narrow window (960, 760) no overflow/clipping | Pass |
| Existing backend endpoints unchanged | Pass (`api.py`) |

Note: the interactive probe's empty-state assertion returned false only because
prior test projects already existed in the temporary recent list; the empty
state was independently confirmed in the recorded screenshot `01`.

---

## 10. Architecture and Regression Assessment

- Backend Python service layer, API routes, project format and persistence
  untouched by this pass; `frontend/src/api.ts` endpoints map 1:1 to
  `vouchreel/app/api.py`.
- React + TypeScript + Vite frontend; pywebview/WebView2 shell unchanged
  (`vouchreel/app/desktop.py`).
- No new runtime dependencies (`package.json`: react, react-dom only).
- UI state separated from backend operations; all data displayed in the
  dashboard/workspace is sourced from API responses.
- Shared tokens/classes centralized in `styles.css`; reusable across future
  milestones.
- No deferred functionality implemented.

---

## 11. Test Results

| Command | Result |
| --- | --- |
| `cd frontend && npm run build` | Pass — tsc clean, Vite build (37 modules; assets including `brand-symbol-*.png` 62.89 kB) |
| `pytest tests/test_app_api.py tests/test_app_projects.py tests/test_app_persistence.py tests/test_app_jobs.py -q` | **28 passed** (independently confirms prior claim) |
| Broader suite: `pytest -q -x --ignore=test_browser --ignore=test_capture --ignore=test_recording` | **734 passed, 2 skipped** |
| Frontend unit/component tests | None exist in the repository (`package.json` has no test script; no `*.test.*` files) |

Browser/capture/recording tests were excluded from the broader run only
because they require external browser/media fixtures; the application-layer
tests relevant to this milestone all ran.

---

## 12. Findings and Severity

### F-01 — P2 — Application shell / typography — Typeface loaded from external CDN

- **Component:** `frontend/index.html` (Google Fonts `<link>`), `styles.css`
  `--font-display/--font-ui`
- **Description:** Plus Jakarta Sans is fetched from `fonts.googleapis.com` at
  runtime. Vouchreel is a local-first/offline desktop application; with no
  internet the app falls back to Segoe UI/system sans.
- **Evidence:** `index.html` preconnect + stylesheet links; dashboard copy
  states “Local · offline-ready” (`Dashboard.tsx:121`); live check confirmed
  font loads only when online.
- **Impact:** Offline launches lose the approved typography (metrics and
  visual identity shift); also introduces an external network dependency from
  a local-first product.
- **Remediation:** Self-host the font files as bundled local assets (WOFF2) or
  lazy-load with a guaranteed local fallback; not required before freezing
  layout, but should be resolved before shipping.

### F-02 — P3 — Workspace — Breadcrumb root “Dashboard” is not interactive

- **Component:** `Workspace.tsx:143–149`
- **Description:** Breadcrumbs are static `<span>`s; users cannot click
  “Dashboard” to return. Dashboard is reachable via the sidebar, so no
  functionality is blocked.
- **Evidence:** Screenshot `04`; code shows plain spans.
- **Remediation:** Make “Dashboard” a button that invokes the existing
  navigation handler.

### F-03 — P3 — Dashboard — Welcome metadata hidden from assistive tech

- **Component:** `Dashboard.tsx:114` (`aria-hidden="true"` on `.welcome-meta`)
- **Description:** Edition/version/runtime metadata is marked decorative.
  Version is duplicated in the footer, but edition text is unavailable to
  screen readers.
- **Remediation:** Remove `aria-hidden` or mark the container as a labelled
  region.

### F-04 — P3 — Workspace — Unused `busy` prop

- **Component:** `Workspace.tsx:119–120` (`busy: _busy; void _busy`)
- **Description:** Prop passed from `App.tsx` but not used; dead parameter.
- **Remediation:** Remove the prop when convenient.

### F-05 — P3 — Dashboard — “Last modified” not available

- **Component:** `Dashboard.tsx` recent-project metadata
- **Description:** Recent rows show `lastOpenedAt` (e.g. “26 min ago”), not
  last-modified time, because the API only exposes `lastOpenedAt`.
- **Impact:** Acceptable; the label is icon-based and truthful, but the brief
  asked for last-modified where available.
- **Remediation:** Optional API extension in a later milestone. Not a
  regression.

### Non-findings (explicitly cleared)

- No fabricated progress/metrics: workflow card explicitly states it is
  architecture, not project progress.
- No SVG variants: master is flattened raster; cropping is the correct
  approach.
- Tagline is sentence case and fully visible at desktop and narrow widths.
- Master logo unchanged.

---

## 13. Outstanding Risks

1. **Offline typography dependency (F-01)** — the only moderate risk to brand
   fidelity in production/offline use.
2. **Font metrics risk on fallback** — minor layout reflow if the web font
   fails; no clipping observed with Segoe UI fallback due to flexible layout.
3. **No automated frontend tests** — visual/runtime verification is manual
   (screenshots + scripted probe). Future milestones should not rely solely on
   screenshots.
4. **Deferred studios are stubs** — intentional; must remain clearly marked
   until implemented.

---

## 14. Final Acceptance Decision

**PASS WITH NOTES**

Rationale:

- No P0 or P1 findings.
- All core GUI-01 Pass 1 functionality is operational and verified live against
  the real backend: launch, navigation, dashboard data, empty state,
  validation, creation, workspace, copy-path, honest placeholders.
- Visual quality meets the intended premium direction: coherent navy/emerald/
  cyan identity, Plus Jakarta Sans hierarchy, bento composition, refined brand
  lockup derived faithfully from the master artwork.
- Architecture and scope are preserved: no backend/API/project-format changes,
  no new dependencies, no deferred functionality implemented.
- Build and tests pass (frontend build clean; 28/28 app tests; 734 broader
  tests).
- Remaining items are moderate (offline font hosting, F-01) or minor (F-02–F-05)
  and do not block freezing the shell, dashboard and design system for
  subsequent milestone work.

The visual foundation is suitable to freeze and extend without reopening the
application shell or redesigning the dashboard.
