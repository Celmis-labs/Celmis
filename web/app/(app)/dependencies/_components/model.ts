// Page-local: no shared component for this yet.
/**
 * The rows of the dependencies table, as plain data.
 *
 * The API gives two lists: package findings (`/findings`) and supply-chain
 * hygiene items (inside the run summary). The table shows both as one list
 * of "things to look at", so this file turns them into one row shape, collapses
 * identical findings across repositories into one row, and filters and orders
 * them. No React in here: it is tested on its own.
 */

import type { DepFinding, DepVuln, HygieneItem } from "@/lib/api";

export type RowKind = "vulnerable" | "outdated" | "hygiene" | "current";
export type SevWord = "critical" | "high" | "medium" | "low" | "none";
export type Group = "finding" | "repository";
export type Recommendation = DepFinding["recommendation"];

/** Provenance fields that ride inside the JSONB `vulns[]` payload; `lib/api.ts`
 *  predates them, so they are read through this narrow view. */
export type VulnMeta = {
  /** pip-audit | npm-audit | pnpm-audit | yarn-audit | govulncheck | … | osv */
  source?: string;
  transitive?: boolean;
  is_dev?: boolean;
  subproject?: string;
};

export function vulnMeta(v: DepVuln): DepVuln & VulnMeta {
  return v as DepVuln & VulnMeta;
}

/** Distinct advisory sources behind a set of findings. */
export function findingSources(fs: readonly DepFinding[]): string[] {
  return Array.from(new Set(fs.flatMap((f) => f.vulns.map((v) => vulnMeta(v).source || "osv"))));
}

export type DepRow = {
  /** Stable across reloads: it goes into the URL as `?open=`. */
  id: string;
  kind: RowKind;
  /** Package name; for hygiene, the kind of finding. */
  name: string;
  ecosystem: string;
  /** What is installed ("" for hygiene). */
  installed: string;
  /** The version to go to: lowest that clears every advisory, else latest. */
  target: string | null;
  sev: SevWord;
  recommendation: Recommendation | null;
  repos: string[];
  /** How many findings or hygiene items stand behind the row. */
  count: number;
  findings: DepFinding[];
  hygiene: HygieneItem[];
  hygieneKind?: string;
  transitive: boolean;
  dev: boolean;
  /** Lower-case text the search box looks in. */
  haystack: string;
};

/** Message key of each recommendation's label. */
export const REC_KEY: Record<Recommendation, string> = {
  update_now: "deps.recUpdateNow",
  update_safe: "deps.recUpdateSafe",
  plan_major: "deps.recPlanMajor",
  ok: "deps.recOk",
};

const SEV_RANK: Record<SevWord, number> = { critical: 4, high: 3, medium: 2, low: 1, none: 0 };
const KIND_RANK: Record<RowKind, number> = { vulnerable: 0, outdated: 1, hygiene: 2, current: 3 };
const REC_RANK: Record<Recommendation, number> = { update_now: 0, plan_major: 1, update_safe: 2, ok: 3 };

export function toSevWord(word: string | null | undefined): SevWord {
  return word === "critical" || word === "high" || word === "medium" || word === "low" ? word : "none";
}

function maxSev(words: readonly SevWord[]): SevWord {
  return words.reduce<SevWord>((a, b) => (SEV_RANK[b] > SEV_RANK[a] ? b : a), "none");
}

/** The shared `Severity` the pill is drawn from (critical, high, medium, low). */
export function sevToPill(sev: SevWord): "critical" | "error" | "warning" | "info" | null {
  switch (sev) {
    case "critical": return "critical";
    case "high": return "error";
    case "medium": return "warning";
    case "low": return "info";
    default: return null;
  }
}

/** Compare two version strings numerically, segment by segment.
 *
 *  Deliberately small: it only has to order the `fixed_in` values of ONE
 *  package's advisories, which come from the same registry and share a shape.
 *  A lexical compare would put "0.9.0" above "0.31.1" and hand an agent a
 *  target that fixes less than the one it replaced.
 *
 *  A pre-release suffix sorts below the same release ("1.2.0-rc1" < "1.2.0"),
 *  which is the safe direction: preferring the release is never wrong. */
export function compareVersions(a: string, b: string): number {
  const parts = (v: string) =>
    v.replace(/^[^0-9]*/, "").split(/[.+-]/).map((x) => {
      const n = Number.parseInt(x, 10);
      return Number.isNaN(n) ? -1 : n;
    });
  const pa = parts(a);
  const pb = parts(b);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] ?? 0;
    const y = pb[i] ?? 0;
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

/** The lowest version that clears EVERY advisory on a package.
 *
 *  `vulns[0].fixed_in` is the first advisory's fix and it is routinely too
 *  low: axios 0.21.1 carries 24 advisories and the first one is fixed in
 *  0.31.1, while the highest needs 0.33.0. An agent told to go to 0.31.1
 *  produces a package that still has advisories against it and a PR that
 *  claims otherwise.
 *
 *  Null when nothing states a fix: then there is no minimal answer to prefer
 *  and the caller falls back to `latest_version`. */
export function minimalSafe(vulns: readonly DepVuln[] | undefined): string | null {
  const fixes = (vulns ?? []).map((v) => v.fixed_in).filter((v): v is string => Boolean(v));
  if (!fixes.length) return null;
  return fixes.reduce((a, b) => (compareVersions(a, b) >= 0 ? a : b));
}

export function kindOf(f: DepFinding): RowKind {
  if (f.vulns.length > 0 || f.severity !== "none") return "vulnerable";
  if (f.outdated !== "none") return "outdated";
  return "current";
}

function strongestRec(fs: readonly DepFinding[]): Recommendation {
  return fs.reduce<Recommendation>(
    (a, f) => (REC_RANK[f.recommendation] < REC_RANK[a] ? f.recommendation : a),
    "ok",
  );
}

function uniqueVulns(fs: readonly DepFinding[]): DepVuln[] {
  const seen = new Map<string, DepVuln>();
  for (const f of fs) for (const v of f.vulns) if (!seen.has(v.id)) seen.set(v.id, v);
  return [...seen.values()];
}

const SEP = "|";

function packageRow(key: string, members: DepFinding[]): DepRow {
  const first = members[0];
  const vulns = uniqueVulns(members);
  const repos = Array.from(new Set(members.map((m) => m.repo_slug)));
  const target = minimalSafe(vulns) ?? first.latest_version;
  return {
    id: key,
    kind: kindOf(first),
    name: first.package,
    ecosystem: first.ecosystem,
    installed: first.current_version,
    target,
    sev: maxSev(members.map((m) => toSevWord(m.severity))),
    recommendation: strongestRec(members),
    repos,
    count: members.length,
    findings: members,
    hygiene: [],
    transitive: members.some((m) => m.vulns.some((v) => vulnMeta(v).transitive)),
    dev: members.every((m) => m.is_dev),
    haystack: [first.package, first.ecosystem, ...repos].join(" ").toLowerCase(),
  };
}

function hygieneKey(h: HygieneItem): string {
  // Lock drift is reported once per package that differs from the lock file:
  // 31 lines that say the same thing about one file. The rest are specific
  // to a package and a place, so they stay apart.
  return h.kind === "lock_drift"
    ? ["h", h.kind, h.repo ?? "", h.location].join(SEP)
    : ["h", h.kind, h.repo ?? "", h.package, h.location, String(h.line ?? "")].join(SEP);
}

function hygieneRow(key: string, items: HygieneItem[]): DepRow {
  const first = items[0];
  const repos = Array.from(new Set(items.map((i) => i.repo).filter((r): r is string => Boolean(r))));
  return {
    id: key,
    kind: "hygiene",
    name: first.kind,
    ecosystem: first.ecosystem,
    installed: "",
    target: null,
    sev: maxSev(items.map((i) => toSevWord(i.severity))),
    recommendation: null,
    repos,
    count: items.length,
    findings: [],
    hygiene: items,
    hygieneKind: first.kind,
    transitive: false,
    dev: false,
    haystack: [first.kind.replace(/_/g, " "), first.kind, first.ecosystem, ...repos,
      ...items.map((i) => i.package)].join(" ").toLowerCase(),
  };
}

/**
 * One row per distinct thing.
 *
 * "finding": the same package at the same version with the same verdict in
 * three repositories is ONE row that names its repositories; "repository":
 * one row per repository's own finding, which the table then heads by
 * repository.
 */
export function buildRows(
  findings: readonly DepFinding[],
  hygiene: readonly HygieneItem[],
  group: Group,
): DepRow[] {
  const packages = new Map<string, DepFinding[]>();
  for (const f of findings) {
    const key = group === "finding"
      ? ["p", f.ecosystem, f.package, f.current_version, kindOf(f)].join(SEP)
      : ["f", f.id].join(SEP);
    const list = packages.get(key);
    if (list) list.push(f); else packages.set(key, [f]);
  }
  const hyg = new Map<string, HygieneItem[]>();
  for (const h of hygiene) {
    const key = hygieneKey(h);
    const list = hyg.get(key);
    if (list) list.push(h); else hyg.set(key, [h]);
  }
  const rows = [
    ...[...packages].map(([k, m]) => packageRow(k, m)),
    ...[...hyg].map(([k, m]) => hygieneRow(k, m)),
  ];
  return sortRows(rows);
}

/** Vulnerable first, worst first; then what is behind; the up-to-date last. */
export function sortRows(rows: readonly DepRow[]): DepRow[] {
  return [...rows].sort((a, b) =>
    KIND_RANK[a.kind] - KIND_RANK[b.kind]
    || SEV_RANK[b.sev] - SEV_RANK[a.sev]
    || (REC_RANK[a.recommendation ?? "ok"] - REC_RANK[b.recommendation ?? "ok"])
    || a.name.localeCompare(b.name)
    || a.id.localeCompare(b.id));
}

export type RowFilters = {
  q: string;
  repo: string;
  eco: string;
  kind: string;
  sev: string;
  rec: string;
};

export function filterRows(rows: readonly DepRow[], f: RowFilters): DepRow[] {
  const q = f.q.trim().toLowerCase();
  return rows.filter((r) =>
    (!q || r.haystack.includes(q))
    && (!f.repo || r.repos.includes(f.repo))
    && (!f.eco || r.ecosystem === f.eco)
    && (!f.kind || r.kind === f.kind)
    && (!f.sev || r.sev === f.sev)
    && (!f.rec || r.recommendation === f.rec));
}

export function hasFilters(f: RowFilters): boolean {
  return Object.values(f).some((v) => v !== "");
}

export const PAGE_SIZE = 20;

export function pageOf<T>(rows: readonly T[], page: number, size = PAGE_SIZE) {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const current = Math.min(Math.max(1, Math.floor(page) || 1), pages);
  const start = (current - 1) * size;
  const slice = rows.slice(start, start + size);
  return {
    page: current,
    rows: slice,
    from: rows.length === 0 ? 0 : start + 1,
    to: start + slice.length,
    total: rows.length,
    hasPrevious: current > 1,
    hasNext: current < pages,
  };
}

// ── hand-off to an agent session ─────────────────────────────────────────

/** One package, one repository. */
export function fixOnePrompt(f: DepFinding): string {
  const target = minimalSafe(f.vulns) ?? f.latest_version ?? "latest safe version";
  return `Update ${f.package} from ${f.current_version} to ${target} in the dependency manifests only (package.json / requirements.txt / pyproject.toml / go.mod / Cargo.toml). Do not touch unrelated dependencies. The change will be pushed to a separate branch and opened as a PR — never commit to the default branch.`;
}

/** Everything in one repository that is not already fine. */
export function fixFromHerePrompt(findings: readonly DepFinding[], repoSlug: string): string {
  const targets = findings
    .filter((r) => r.repo_slug === repoSlug && r.recommendation !== "ok")
    .slice(0, 25);
  const lines = targets.map((r) => {
    // The arrow points at the TARGET, and the target is the minimal safe
    // version — not `latest_version`. It used to point at latest while the
    // footer asked for "the minimal safe upgrade", so the instruction
    // contradicted the data on every line. An agent following the arrows
    // took axios 0.21.1 -> 1.19.0, node-fetch 2.6.0 -> 3.3.2 (ESM-only),
    // express 4.16.0 -> 5.2.1 and ws 6.2.1 -> 8.21.3: four majors crossed
    // in a change the button calls safe.
    const safe = minimalSafe(r.vulns);
    const ids = r.vulns.map((v) => v.cve || v.id).filter(Boolean).join(", ");
    const target = safe ?? r.latest_version ?? "latest";
    const note = safe
      ? ` (clears all ${r.vulns.length} advisory/advisories; latest is ${r.latest_version ?? "unknown"})`
      : ` (no advisories — version drift only; latest is ${r.latest_version ?? "unknown"})`;
    return `- ${r.package}: ${r.current_version} -> ${target}${note}${ids ? ` [${ids}]` : ""}`;
  });
  return `Update the following dependencies and make sure the project still builds:\n\n${lines.join("\n")}\n\n` +
    `Go to the version after the arrow — it is the LOWEST version that clears every advisory on that package. ` +
    `Do NOT go to the latest version instead: a larger jump is more breaking change for no additional security. ` +
    `If a listed target is impossible (a peer conflict, an incompatible runtime), say so in the summary rather than jumping further. ` +
    `Adjust code only where an upgrade forces it, and explain each change.`;
}

export function agentHref(prompt: string, repoSlug: string): string {
  return `/claude?${new URLSearchParams({ prompt, repo: repoSlug }).toString()}`;
}
