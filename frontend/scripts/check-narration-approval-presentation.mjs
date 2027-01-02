/**
 * Compile and run the focused narration approval-presentation checks without
 * adding a test dependency: uses the repo's existing TypeScript compiler,
 * builds into a temporary directory and executes the compiled module.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(here, "..");
const tscPath = join(frontendRoot, "node_modules", "typescript", "bin", "tsc");
const outDir = mkdtempSync(join(tmpdir(), "vouchreel-approval-presentation-checks-"));

function assertSource(source, pattern, message) {
  if (!pattern.test(source)) throw new Error(message);
}

const studioSource = readFileSync(
  join(frontendRoot, "src", "screens", "NarrationStudio.tsx"),
  "utf8",
);
const workspaceSource = readFileSync(
  join(frontendRoot, "src", "screens", "Workspace.tsx"),
  "utf8",
);

// Three primary Narration Studio sections, in order.
const overviewIndex = studioSource.indexOf('id="narration-overview"');
const scriptIndex = studioSource.indexOf('id="narration-script-approval"');
const configIndex = studioSource.indexOf('id="narration-configuration"');
if (!(overviewIndex >= 0 && scriptIndex > overviewIndex && configIndex > scriptIndex)) {
  throw new Error(
    "Narration Studio must render exactly three primary sections in order: Overview & Readiness, Narration Script & Approval, Narration Configuration & Synthesis",
  );
}
if (
  !/Overview &amp; Readiness/.test(studioSource) ||
  !/Narration Script &amp; Approval/.test(studioSource) ||
  !/Narration Configuration &amp; Synthesis/.test(studioSource)
) {
  throw new Error("Narration Studio section headings must match the three-section structure");
}
if (/narration-grid|narration-side|narration-synthesis-title.*narration-card/.test(studioSource)) {
  throw new Error("Legacy separate Narration Studio card layout must be removed");
}
if (/<audio\b|<video\b|waveform|AudioContext/i.test(studioSource)) {
  throw new Error("Narration Studio must not simulate audio playback or waveforms");
}
// Approval presentation lives inside the Script section, with a single
// approval title id and no duplicated separate approval card.
if ((studioSource.match(/id="narration-approval-title"/g) ?? []).length !== 1) {
  throw new Error("Approval presentation must exist once inside the Script section");
}
assertSource(
  studioSource,
  /workflow \{overviewReadiness\.workflowStepCount === 1 \? "step" : "steps"\}/,
  "Overview displays the workflow step count",
);
assertSource(
  studioSource,
  /ready to approve/,
  "Overview displays the ready-to-approve segment count",
);
assertSource(
  studioSource,
  /\["Configuration", overviewReadiness\.configuration\][\s\S]*\["Approval", overviewReadiness\.approval\][\s\S]*\["Audio", overviewReadiness\.audio\]/,
  "Overview renders Configuration, Approval and Audio as distinct status groups",
);
assertSource(
  studioSource,
  /Save configuration/,
  "Configuration keeps an explicit Save configuration action",
);
assertSource(
  studioSource,
  /synthesisActionEnabled\([\s\S]*hasTtsDraft/,
  "Synthesis is disabled while configuration has unsaved changes",
);
assertSource(
  studioSource,
  /synthesisActionHint\([\s\S]*hasTtsDraft/,
  "Synthesis explains that unsaved configuration must be saved first",
);
assertSource(
  studioSource,
  /onClick=\{overviewReadiness\.nextAction\.onClick\}/,
  "Overview next-action button wires a real handler",
);
assertSource(
  studioSource,
  /const openExportSection = useCallback\(\(\) => \{\s*onNavigate\?\.\("export"\);\s*\}, \[onNavigate\]\);/,
  "Proceed to Export uses the existing workspace navigation callback",
);
assertSource(
  workspaceSource,
  /<NarrationStudio[\s\S]*onNavigate=\{onNavigate\}/,
  "Workspace passes its state-driven navigation to Narration Studio",
);

try {
  execFileSync(
    process.execPath,
    [
      tscPath,
      join(frontendRoot, "scripts", "narrationApprovalPresentation.checks.ts"),
      "--module",
      "commonjs",
      "--target",
      "ES2020",
      "--strict",
      "--skipLibCheck",
      "--esModuleInterop",
      "--moduleResolution",
      "node",
      "--outDir",
      outDir,
    ],
    { stdio: "inherit", cwd: frontendRoot },
  );
  const compiled = join(outDir, "scripts", "narrationApprovalPresentation.checks.js");
  await import(pathToFileURL(compiled).href);
} finally {
  rmSync(outDir, { recursive: true, force: true });
}
