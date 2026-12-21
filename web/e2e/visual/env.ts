/**
 * Everything the harness reads from the environment, in one place.
 *
 * Nothing here has a default that points at a real instance or carries a
 * credential: the instance and the account come from the environment, every
 * time, and a missing one is named in the error.
 */

import os from "node:os";
import path from "node:path";

export type Mode = "capture" | "compare";

const WEB_ROOT = path.resolve(__dirname, "..", "..");

/** `capture` writes the baseline, `compare` checks against it. Compare is the
 *  default because it is the one that cannot overwrite anything. */
export function mode(): Mode {
  const raw = (process.env.CELMIS_E2E_MODE ?? "compare").trim().toLowerCase();
  if (raw === "capture" || raw === "compare") return raw;
  throw new Error(`CELMIS_E2E_MODE must be "capture" or "compare", got "${raw}".`);
}

/** Where baseline screenshots live. Outside the repository by default: they
 *  are pictures of whatever instance was captured, which is not source. */
export function baselineDir(): string {
  const raw = process.env.CELMIS_E2E_BASELINE_DIR?.trim();
  return raw ? path.resolve(raw) : path.join(os.homedir(), ".celmis-e2e", "baseline");
}

/** Playwright's output: diff images, actual screenshots, traces. */
export function outputDir(): string {
  const raw = process.env.CELMIS_E2E_OUTPUT_DIR?.trim();
  return raw ? path.resolve(raw) : path.join(WEB_ROOT, "test-results");
}

/** Console, network and accessibility reports. Next to the baseline when
 *  capturing, so the baseline carries its own findings; next to the diffs
 *  when comparing, so a compare never rewrites what the baseline recorded. */
export function reportDir(): string {
  const raw = process.env.CELMIS_E2E_REPORT_DIR?.trim();
  if (raw) return path.resolve(raw);
  return mode() === "capture"
    ? path.join(baselineDir(), "reports")
    : path.join(outputDir(), "reports");
}

/** The signed-in browser state and this run's resolved routes. It holds a
 *  session cookie, so it is ignored by git and never leaves the machine. */
export function authDir(): string {
  // Two runs that share this folder overwrite each other's session. Give each its own with the variable.
  return process.env.CELMIS_E2E_AUTH_DIR || path.join(WEB_ROOT, "e2e", ".auth");
}

export const STORAGE_STATE = () => path.join(authDir(), "state.json");
export const RUN_FILE = () => path.join(authDir(), "run.json");
export const STATE_OWNER = () => path.join(authDir(), "owner.json");
/** When the form was last filled in. A saved session is reused only while it is young. */
export const SIGNED_IN_AT = () => path.join(authDir(), "signed-in-at");
/** The API token behind a session lasts about an hour and a saved copy cannot renew it, so a run that
 *  reused an old session got signed out half-way (every page after that was the login form). */
export const MAX_SESSION_AGE_MS = 20 * 60_000;
export const BASELINE_META = () => path.join(baselineDir(), "baseline.json");

/** Share of pixels that may differ before a page fails. Small on purpose:
 *  the same browser on the same machine renders the same page identically,
 *  so the allowance is for sub-pixel noise, not for a moved button. */
export function maxDiffPixelRatio(): number {
  const raw = process.env.CELMIS_E2E_MAX_DIFF_RATIO?.trim();
  if (!raw) return 0.0001;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 0 || value > 1) {
    throw new Error(`CELMIS_E2E_MAX_DIFF_RATIO must be a number between 0 and 1, got "${raw}".`);
  }
  return value;
}

/** Retake some pictures of an existing baseline without starting a new one:
 *  a capture that keeps the baseline's frozen clock, workspace and detail
 *  objects. For a page that got a mask after the baseline was taken. */
export function retake(): boolean {
  return process.env.CELMIS_E2E_RETAKE?.trim() === "1";
}

/** Slug of the workspace to look at, for an account that has several. Read
 *  when capturing; a compare uses the one the baseline was captured in. Unset
 *  means whatever the instance opens by default. */
export function workspaceSlug(): string | undefined {
  return process.env.CELMIS_E2E_WORKSPACE?.trim() || undefined;
}

export type Target = { baseUrl: string; email: string; password: string };

const REQUIRED = ["CELMIS_E2E_BASE_URL", "CELMIS_E2E_EMAIL", "CELMIS_E2E_PASSWORD"] as const;

/** The instance and the account, or an error that names what is missing.
 *  Called by the sign-in step, so a run without them fails there, once, with
 *  the variable names, and not as fifty timeouts on a login page. */
export function requireTarget(): Target {
  const missing = REQUIRED.filter((name) => !process.env[name]?.trim());
  if (missing.length > 0) {
    throw new Error(
      `Missing environment variable${missing.length > 1 ? "s" : ""}: ${missing.join(", ")}. ` +
        "The visual tests need a running Celmis instance and an account on it: " +
        "set CELMIS_E2E_BASE_URL (for example http://localhost:8081), CELMIS_E2E_EMAIL and " +
        "CELMIS_E2E_PASSWORD. See web/e2e/README.md.",
    );
  }
  const baseUrl = process.env.CELMIS_E2E_BASE_URL!.trim().replace(/\/+$/, "");
  try {
    new URL(baseUrl);
  } catch {
    throw new Error(`CELMIS_E2E_BASE_URL is not a URL: "${baseUrl}".`);
  }
  return {
    baseUrl,
    email: process.env.CELMIS_E2E_EMAIL!.trim(),
    password: process.env.CELMIS_E2E_PASSWORD!,
  };
}

/** The base URL if it is set, without insisting. The config needs a value to
 *  load at all (`--list`, an editor's test explorer); the sign-in step is the
 *  one that insists. */
export function baseUrlOrUndefined(): string | undefined {
  return process.env.CELMIS_E2E_BASE_URL?.trim().replace(/\/+$/, "") || undefined;
}

