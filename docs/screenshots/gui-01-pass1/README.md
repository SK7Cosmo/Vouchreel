# GUI-01 Pass 1 — verification screenshots

Captured from the running Vouchreel application (local API server + built
frontend) with Playwright/Chromium at 1480×940, plus a 1000×700 narrow-window
capture. No mockups; project data shown is a real project created during the
capture run in a temporary folder.

| File | Screen |
| --- | --- |
| `01-dashboard-empty-state.png` | Dashboard with no projects (empty state) |
| `02-create-project.png` | Create Project, valid destination |
| `03-create-validation.png` | Create Project, empty name → problem shown, submit disabled |
| `04-project-workspace.png` | Project Workspace (Overview) after creation |
| `05-workspace-upcoming.png` | Deferred section placeholder (Recording Studio) |
| `06-dashboard-recent-projects.png` | Dashboard with the created project in Recent projects |
| `07-dashboard-narrow.png` | Dashboard at 1000×700 (no horizontal overflow) |
| `08-production-workflow.png` | Five-stage production workflow overview card |

Verified during capture: app launch, sidebar navigation, project creation
validation, project creation opening the workspace, deferred sections marked
unavailable, recent-projects list populated from actual data.

### Brand lockup refinement (after `01`–`08`: before)

| File | Screen |
| --- | --- |
| `09-brand-lockup-after.png` | Dashboard with refined sidebar lockup (real master symbol, sentence-case tagline) |
| `10-brand-lockup-crop.png` | Close-up of the sidebar lockup |
| `11-brand-narrow-1000.png` | Dashboard at 1000×700 — lockup intact, no overflow |
| `12-brand-icon-rail.png` | Symbol-only lockup at 390px (icon rail) |

Before: `01-dashboard-empty-state.png` (previous approximated SVG mark and
uppercase micro-tagline). Variants live in `branding/variants/`.

## Known limitations

- Plus Jakarta Sans is loaded from Google Fonts; offline, the UI falls back to
  Segoe UI/system sans with the same layout.
- Recording, Workflow Editor, Narration, Presentation, Verification and Export
  remain placeholders (subsequent GUI milestones), clearly marked in the sidebar.
