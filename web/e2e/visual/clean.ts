/**
 * Runs once before the first page: removes the per-page report files of an
 * earlier run, so a page that is no longer visited does not stay in the
 * merged reports. Only the harness's own JSON files are removed; baseline
 * pictures are overwritten one by one in capture mode and never deleted.
 *
 * Here and not in the config: the config is loaded again by every worker,
 * and a worker starting late would delete what the others had written.
 */

import fs from "node:fs";
import path from "node:path";

import { reportDir, retake } from "./env";

export default function cleanPageReports(): void {
  // A retake replaces the reports of the pages it visits and keeps the rest.
  if (retake()) return;
  const pagesDir = path.join(reportDir(), "pages");
  if (!fs.existsSync(pagesDir)) return;
  for (const file of fs.readdirSync(pagesDir)) {
    // Only what this harness wrote: a page report, named like a screenshot and
    // holding the fields of one. The report folder can be pointed anywhere
    // (CELMIS_E2E_REPORT_DIR), so nothing else in it is ever touched.
    if (!/^[a-z0-9-]+\.(dark|light)\.\d+x\d+\.json$/.test(file)) continue;
    const full = path.join(pagesDir, file);
    try {
      const report = JSON.parse(fs.readFileSync(full, "utf8")) as { name?: unknown; route?: unknown };
      if (typeof report.name === "string" && typeof report.route === "string") fs.rmSync(full);
    } catch {
      // Not ours (or not readable): leave it.
    }
  }
}
