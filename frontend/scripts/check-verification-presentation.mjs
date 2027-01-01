/**
 * Compile and run the focused Verification Editor presentation checks without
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
const outDir = mkdtempSync(join(tmpdir(), "vouchreel-verification-checks-"));

function assertSource(source, pattern, message) {
  if (!pattern.test(source)) throw new Error(message);
}

// Focused source regression guards for project-switch hardening in the
// Verification Editor. Poll, load, and run responses are gated by the active
// project identity (path + generation), previous-project state is cleared on
// switch, and Workspace isolates the editor by unique project path.
const editorSource = readFileSync(
  join(frontendRoot, "src", "screens", "VerificationEditor.tsx"),
  "utf8",
);
const workspaceSource = readFileSync(
  join(frontendRoot, "src", "screens", "Workspace.tsx"),
  "utf8",
);
assertSource(
  editorSource,
  /activeIdentity\.current\.projectPath !== projectPath/,
  "projectPath changes must advance the active project identity generation",
);
assertSource(
  editorSource,
  /if \(!verificationPollIsCurrent\(pollIdentity, activeIdentity\.current\)\) return;/,
  "in-flight job polls must be discarded after a project identity change",
);
assertSource(
  editorSource,
  /if \(requestId !== loadRequestId\.current\) return;[\s\S]*verificationPollIsCurrent\(loadIdentity, activeIdentity\.current\)/,
  "in-flight loads must preserve loadRequestId and project identity guards",
);
assertSource(
  editorSource,
  /if \(stateProjectPath !== projectPath\) \{[\s\S]*setLatest\(null\);[\s\S]*setLoadError\(null\);[\s\S]*setRunningJob\(null\);[\s\S]*setRunError\(null\);[\s\S]*\}/,
  "projectPath changes must reset previous project state during render",
);
assertSource(
  editorSource,
  /useEffect\(\(\) => \{[\s\S]*setLatest\(null\);[\s\S]*setLoadError\(null\);[\s\S]*setRunningJob\(null\);[\s\S]*setRunError\(null\);[\s\S]*void load\(\);[\s\S]*\}, \[load, stopPolling, projectPath\]\);/,
  "projectPath changes must clear previous report and job state before loading",
);
assertSource(
  workspaceSource,
  /<VerificationEditor[\s\S]*key=\{project\.path\}[\s\S]*projectPath=\{project\.path\}/,
  "Workspace must isolate VerificationEditor by unique project path",
);

try {
  execFileSync(
    process.execPath,
    [
      tscPath,
      join(frontendRoot, "scripts", "verificationPresentation.checks.ts"),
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
  const compiled = join(outDir, "scripts", "verificationPresentation.checks.js");
  await import(pathToFileURL(compiled).href);
} finally {
  rmSync(outDir, { recursive: true, force: true });
}
