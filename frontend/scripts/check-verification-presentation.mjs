/**
 * Compile and run the focused Verification Editor presentation checks without
 * adding a test dependency: uses the repo's existing TypeScript compiler,
 * builds into a temporary directory and executes the compiled module.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(here, "..");
const tscPath = join(frontendRoot, "node_modules", "typescript", "bin", "tsc");
const outDir = mkdtempSync(join(tmpdir(), "vouchreel-verification-checks-"));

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
