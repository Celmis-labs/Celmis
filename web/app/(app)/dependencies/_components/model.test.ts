import { describe, expect, it } from "vitest";

import type { DepFinding, HygieneItem } from "@/lib/api";
import {
  buildRows, compareVersions, filterRows, fixFromHerePrompt, fixOnePrompt, minimalSafe, pageOf,
  sevToPill, type RowFilters,
} from "./model";

const NONE: RowFilters = { q: "", repo: "", eco: "", kind: "", sev: "", rec: "" };

function finding(over: Partial<DepFinding> = {}): DepFinding {
  return {
    id: "f1", repo_slug: "org/a", ecosystem: "npm", package: "axios",
    current_version: "0.21.1", latest_version: "1.7.0", outdated: "major", is_dev: false,
    vulns: [], severity: "none", recommendation: "plan_major", ...over,
  };
}
const vuln = (id: string, fixed: string | null, severity = "high") =>
  ({ id, cve: null, severity, summary: "", fixed_in: fixed, url: "" });

describe("compareVersions / minimalSafe", () => {
  it("orders numerically, not lexically", () => {
    expect(compareVersions("0.9.0", "0.31.1")).toBe(-1);
    expect(compareVersions("1.2.0-rc1", "1.2.0")).toBe(-1);
    expect(compareVersions("v2.0.0", "2.0.0")).toBe(0);
  });
  it("is the highest fix, so one upgrade clears every advisory", () => {
    expect(minimalSafe([vuln("a", "0.31.1"), vuln("b", "0.33.0"), vuln("c", null)])).toBe("0.33.0");
    expect(minimalSafe([vuln("a", null)])).toBeNull();
  });
});

describe("buildRows", () => {
  const same = (id: string, repo: string) =>
    finding({ id, repo_slug: repo, vulns: [vuln("v1", "0.33.0")], severity: "high", recommendation: "update_now" });

  it("collapses identical findings across repositories into one row", () => {
    const rows = buildRows([same("1", "org/a"), same("2", "org/b"), same("3", "org/c")], [], "finding");
    expect(rows).toHaveLength(1);
    expect(rows[0].repos).toEqual(["org/a", "org/b", "org/c"]);
    expect(rows[0].count).toBe(3);
    expect(rows[0].kind).toBe("vulnerable");
    expect(rows[0].target).toBe("0.33.0");
  });

  it("keeps one row per finding when grouped by repository", () => {
    expect(buildRows([same("1", "org/a"), same("2", "org/b")], [], "repository")).toHaveLength(2);
  });

  it("does not merge the same package at different versions or verdicts", () => {
    const rows = buildRows(
      [same("1", "org/a"), finding({ id: "2", current_version: "0.20.0" }), finding({ id: "3", repo_slug: "org/b" })],
      [], "finding",
    );
    expect(rows).toHaveLength(3);
  });

  it("collapses lock drift of one file into one row with its count", () => {
    const drift = (pkg: string): HygieneItem => ({
      repo: "org/a", kind: "lock_drift", severity: "low", ecosystem: "npm", package: pkg,
      detail: "differs", location: "package-lock.json",
    });
    const other: HygieneItem = { ...drift("x"), kind: "install_script", package: "esbuild", location: "package.json" };
    const rows = buildRows([], [drift("a"), drift("b"), drift("c"), other], "finding");
    const lock = rows.find((r) => r.hygieneKind === "lock_drift")!;
    expect(lock.count).toBe(3);
    expect(rows).toHaveLength(2);
  });

  it("puts the worst vulnerable package first and up-to-date ones last", () => {
    const rows = buildRows([
      finding({ id: "ok", package: "zzz", outdated: "none", recommendation: "ok" }),
      finding({ id: "low", package: "aaa", vulns: [vuln("l", "1.0.1", "low")], severity: "low", recommendation: "update_now" }),
      finding({ id: "crit", package: "mmm", vulns: [vuln("c", "2.0.0", "critical")], severity: "critical", recommendation: "update_now" }),
    ], [], "finding");
    expect(rows.map((r) => r.name)).toEqual(["mmm", "aaa", "zzz"]);
    expect(rows[2].kind).toBe("current");
  });
});

describe("filterRows / pageOf", () => {
  const rows = buildRows([
    finding({ id: "1", package: "axios", repo_slug: "org/a" }),
    finding({ id: "2", package: "lodash", repo_slug: "org/b", ecosystem: "pypi" }),
  ], [], "finding");

  it("narrows by search text, repository and ecosystem", () => {
    expect(filterRows(rows, { ...NONE, q: "AXI" }).map((r) => r.name)).toEqual(["axios"]);
    expect(filterRows(rows, { ...NONE, repo: "org/b" }).map((r) => r.name)).toEqual(["lodash"]);
    expect(filterRows(rows, { ...NONE, eco: "pypi" })).toHaveLength(1);
    expect(filterRows(rows, { ...NONE, kind: "vulnerable" })).toHaveLength(0);
  });

  it("pages and clamps", () => {
    const list = Array.from({ length: 109 }, (_, i) => i);
    const p1 = pageOf(list, 1, 50);
    expect([p1.from, p1.to, p1.total, p1.hasPrevious, p1.hasNext]).toEqual([1, 50, 109, false, true]);
    const p3 = pageOf(list, 99, 50);
    expect([p3.page, p3.from, p3.to, p3.hasNext]).toEqual([3, 101, 109, false]);
    expect(pageOf([], 1).from).toBe(0);
  });
});

describe("severity and hand-off", () => {
  it("maps severity words onto the shared pill", () => {
    expect(sevToPill("high")).toBe("error");
    expect(sevToPill("none")).toBeNull();
  });

  it("hands over the lowest safe version, never the latest", () => {
    const f = finding({ vulns: [vuln("a", "0.31.1"), vuln("b", "0.33.0")], severity: "high", recommendation: "update_now" });
    expect(fixOnePrompt(f)).toContain("from 0.21.1 to 0.33.0");
    const prompt = fixFromHerePrompt([f, finding({ id: "x", repo_slug: "org/other" })], "org/a");
    expect(prompt).toContain("- axios: 0.21.1 -> 0.33.0 (clears all 2 advisory/advisories; latest is 1.7.0)");
    expect(prompt).not.toContain("org/other");
  });
});
