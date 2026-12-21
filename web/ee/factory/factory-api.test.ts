import { describe, expect, it } from "vitest";

import type { FactoryStatusDoc } from "@/lib/factory";

import { repoPickable } from "./factory-api";

const base: FactoryStatusDoc = {
  licensed: true, trial: false, expires_at: null, ended: false, limits: null,
  tasks_used: 0, repos_used: null, trial_repos: [], installation_id: "inst",
  has_access: true, can_grant: false, grantors: [],
};
const doc = (o: Partial<FactoryStatusDoc>): FactoryStatusDoc => ({ ...base, ...o });

describe("repoPickable", () => {
  const trial = doc({
    licensed: true, trial: true, limits: { repos: 2 }, repos_used: 1, trial_repos: ["org/a"],
  });
  it("lets a counted repository be picked again and one new one fill the free place", () => {
    expect(repoPickable(trial, [], "org/a")).toBe(true);
    expect(repoPickable(trial, [], "org/b")).toBe(true);
    expect(repoPickable(trial, ["org/b"], "org/c")).toBe(false);
    expect(repoPickable(trial, ["org/b"], "org/a")).toBe(true);
  });
  it("allows only counted repositories once the limit is reached", () => {
    const full = { ...trial, repos_used: 2 };
    expect(repoPickable(full, [], "org/a")).toBe(true);
    expect(repoPickable(full, [], "org/b")).toBe(false);
  });
  it("caps any licence at 20 repositories", () => {
    const picked = Array.from({ length: 20 }, (_, i) => `o/r${i}`);
    const paid = doc({ licensed: true });
    expect(repoPickable(paid, picked.slice(0, 19), "o/x")).toBe(true);
    expect(repoPickable(paid, picked, "o/x")).toBe(false);
    expect(repoPickable(paid, picked, "o/r3")).toBe(true);
  });
});
