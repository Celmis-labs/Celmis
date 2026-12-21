/**
 * Runs once after the last page: folds the per-page files into the three
 * reports a person reads.
 *
 *   console-network.json  console errors, failed requests, refused writes
 *   axe.json              accessibility violations per page and in total
 *   summary.json          what was covered, what was skipped and why
 */

import fs from "node:fs";
import path from "node:path";

import { mode, reportDir } from "./env";
import {
  ALLOWED_CONSOLE,
  ALLOWED_REQUEST_FAILURES,
  ALLOWED_WRITES,
  KNOWN_FINDINGS,
  type Finding,
} from "./page-checks";
import { GLOBAL_MASKS, NOT_COVERED, ROUTES } from "./routes";

type AxeViolation = { id: string; impact: string | null; help: string; nodes: number; targets: string[] };

type PageReport = {
  name: string;
  route: string;
  theme: string;
  viewport: string;
  skipped?: string;
  excluded?: string;
  rateLimitedAttempts?: number;
  finalPath?: string;
  redirected?: boolean;
  status?: number | null;
  unsettled?: string[];
  consoleErrors?: Finding[];
  requestFailures?: Finding[];
  blockedWrites?: string[];
  thirdPartyRequests?: string[];
  axe?: { violations?: AxeViolation[]; error?: string };
};

function write(name: string, value: unknown): void {
  fs.writeFileSync(path.join(reportDir(), name), JSON.stringify(value, null, 2) + "\n");
}

function count<T>(items: T[], key: (item: T) => string): Record<string, number> {
  const totals: Record<string, number> = {};
  for (const item of items) totals[key(item)] = (totals[key(item)] ?? 0) + 1;
  return Object.fromEntries(Object.entries(totals).sort((a, b) => b[1] - a[1]));
}

export default function mergeReports(): void {
  const pagesDir = path.join(reportDir(), "pages");
  if (!fs.existsSync(pagesDir)) return;
  const pages = fs
    .readdirSync(pagesDir)
    .filter((file) => file.endsWith(".json"))
    .sort()
    .map((file) => JSON.parse(fs.readFileSync(path.join(pagesDir, file), "utf8")) as PageReport);

  const visited = pages.filter((page) => !page.skipped && !page.excluded);
  const excluded = pages.filter((page) => page.excluded);
  const skipped = pages.filter((page) => page.skipped);
  // `open` is every real finding, known or new; `fresh` is what fails a page.
  const open = (list: Finding[] | undefined) => (list ?? []).filter((entry) => !entry.allowedBecause);
  const fresh = (list: Finding[] | undefined) => open(list).filter((entry) => !entry.known);
  const allowed = (list: Finding[] | undefined) => (list ?? []).filter((entry) => entry.allowedBecause);

  write("console-network.json", {
    allowed: {
      console: ALLOWED_CONSOLE.map((entry) => ({ pattern: String(entry.pattern), reason: entry.reason })),
      requestFailures: ALLOWED_REQUEST_FAILURES.map((entry) => ({
        pattern: String(entry.pattern),
        reason: entry.reason,
      })),
      writes: ALLOWED_WRITES.map((entry) => ({ pattern: String(entry.pattern), reason: entry.reason })),
    },
    knownFindings: KNOWN_FINDINGS.map((entry) => ({
      route: entry.route,
      text: String(entry.text),
      reason: entry.reason,
    })),
    totals: {
      pages: visited.length,
      pagesWithConsoleErrors: visited.filter((page) => open(page.consoleErrors).length > 0).length,
      consoleErrors: visited.reduce((sum, page) => sum + open(page.consoleErrors).length, 0),
      pagesWithFailedRequests: visited.filter((page) => open(page.requestFailures).length > 0).length,
      failedRequests: visited.reduce((sum, page) => sum + open(page.requestFailures).length, 0),
      // Of the above, the ones not on the known list: these fail their page.
      newConsoleErrors: visited.reduce((sum, page) => sum + fresh(page.consoleErrors).length, 0),
      newFailedRequests: visited.reduce((sum, page) => sum + fresh(page.requestFailures).length, 0),
      allowedConsoleErrors: visited.reduce((sum, page) => sum + allowed(page.consoleErrors).length, 0),
      allowedFailedRequests: visited.reduce((sum, page) => sum + allowed(page.requestFailures).length, 0),
      blockedWrites: count(visited.flatMap((page) => page.blockedWrites ?? []), (line) => line),
      thirdPartyOrigins: count(visited.flatMap((page) => page.thirdPartyRequests ?? []), (line) => line),
    },
    pages: Object.fromEntries(
      visited.map((page) => [
        page.name,
        {
          consoleErrors: open(page.consoleErrors).map((entry) => entry.text),
          requestFailures: open(page.requestFailures).map((entry) => entry.text),
          allowed: [...allowed(page.consoleErrors), ...allowed(page.requestFailures)],
          blockedWrites: page.blockedWrites ?? [],
          thirdPartyRequests: page.thirdPartyRequests ?? [],
        },
      ]),
    ),
  });

  const violations = visited.flatMap((page) =>
    (page.axe?.violations ?? []).map((violation) => ({ ...violation, page: page.name })),
  );
  const byRule: Record<string, { impact: string | null; help: string; pages: number; nodes: number }> = {};
  for (const violation of violations) {
    const rule = (byRule[violation.id] ??= { impact: violation.impact, help: violation.help, pages: 0, nodes: 0 });
    rule.pages += 1;
    rule.nodes += violation.nodes;
  }
  write("axe.json", {
    totals: {
      pages: visited.length,
      pagesWithViolations: visited.filter((page) => (page.axe?.violations ?? []).length > 0).length,
      pagesNotScanned: visited.filter((page) => page.axe?.error).map((page) => page.name),
      violations: violations.length,
      nodes: violations.reduce((sum, violation) => sum + violation.nodes, 0),
      byImpact: count(violations, (violation) => violation.impact ?? "unknown"),
    },
    byRule: Object.fromEntries(Object.entries(byRule).sort((a, b) => b[1].nodes - a[1].nodes)),
    pages: Object.fromEntries(visited.map((page) => [page.name, page.axe ?? null])),
  });

  write("summary.json", {
    mode: mode(),
    routesInMap: ROUTES.length,
    routesVisited: new Set(visited.map((page) => page.route)).size,
    screenshots: visited.length,
    skipped: Object.fromEntries(skipped.map((page) => [page.name, page.skipped])),
    notCovered: NOT_COVERED,
    // Pages the instance rate-limited. `retried` ones were opened again after
    // the wait and photographed clean; `excluded` ones have no picture.
    rateLimited: {
      retried: Object.fromEntries(
        visited.filter((page) => (page.rateLimitedAttempts ?? 0) > 0).map((page) => [page.name, page.rateLimitedAttempts]),
      ),
      excluded: Object.fromEntries(excluded.map((page) => [page.name, page.excluded])),
    },
    redirected: Object.fromEntries(
      visited.filter((page) => page.redirected).map((page) => [page.name, page.finalPath]),
    ),
    errorStatus: Object.fromEntries(
      visited.filter((page) => (page.status ?? 0) >= 400).map((page) => [page.name, page.status]),
    ),
    unsettled: Object.fromEntries(
      visited.filter((page) => (page.unsettled ?? []).length > 0).map((page) => [page.name, page.unsettled]),
    ),
    hidden: Object.fromEntries(
      ROUTES.filter((route) => (route.hidden ?? []).length > 0).map((route) => [route.slug, route.hidden]),
    ),
    masks: {
      everywhere: GLOBAL_MASKS,
      perRoute: Object.fromEntries(
        ROUTES.filter((route) => (route.masks ?? []).length > 0).map((route) => [route.slug, route.masks]),
      ),
    },
  });
}
